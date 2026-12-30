# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What a release is made of is listed with versions and sha256s (packaging/locks, mint/core/video-addon.lock.txt), the lists
fit requirements.txt and extras.py, and nothing in packaging/ or the workflows installs anything else from PyPI."""
import re
from pathlib import Path

import pytest

from mint.core import extras

packaging = pytest.importorskip("packaging.requirements")

ROOT = Path(__file__).resolve().parent.parent
LOCKS = ROOT / "packaging" / "locks"
VIDEO = ROOT / "mint" / "core" / "video-addon.lock.txt"
AGAIN = "run scripts/lock_deps.sh"


def name(text: str) -> str:
    return re.sub(r"[-_.]+", "-", text).lower()


def listed(file: Path) -> dict:
    """name -> (version or address, its hashes)."""
    found, last = {}, None
    for line in file.read_text().splitlines():
        if m := re.match(r"([A-Za-z0-9][\w.-]*)(?:==([^\s;\\]+)| @ (\S+))", line):
            last = name(m[1])
            found[last] = (m[2] or m[3], [])
        elif m := re.match(r"\s+--hash=sha256:([0-9a-f]{64})\b", line):
            found[last][1].append(m[1])
        else:
            assert not line.strip() or line.startswith("#"), f"{file.name}: {line!r}"
    return found


def wanted(lines) -> list:
    return [packaging.Requirement(text) for line in lines if (text := re.sub(r"\s+#.*|^#.*", "", line).strip())]


@pytest.mark.parametrize("file", [*sorted(LOCKS.glob("*.txt")), VIDEO], ids=lambda f: f.name)
def test_every_library_has_a_version_and_a_checksum(file):
    found = listed(file)
    assert found and not [n for n, (_version, hashes) in found.items() if not hashes]


def test_the_lists_fit_what_mint_asks_for():
    have = {**listed(LOCKS / "openwakeword.txt"), **listed(LOCKS / "app.txt")}
    asked = wanted((ROOT / "requirements.txt").read_text().splitlines())
    assert len(asked) > 15
    video, tools = listed(VIDEO), listed(LOCKS / "tools.txt")
    for want, found in [(r, have) for r in asked if r.name != "anthropic"] + [(r, video) for r in wanted(extras.VIDEO.specs)]:
        assert name(want.name) in found, f"{want}: {AGAIN}"
        assert want.specifier.contains(found[name(want.name)][0], prereleases=True), f"{want}: {AGAIN}"
    address, digest = extras.CLAUDE_SDK.specs[0].removeprefix("anthropic @ ").split("#sha256=")
    assert have["anthropic"][0].split("#")[0] == address and have["anthropic"][1] == [digest], AGAIN
    assert {"delocate", "dmgbuild"} <= set(tools) and {"setuptools", "wheel"} <= set(listed(LOCKS / "pyaudio-build.txt"))


def test_a_release_installs_only_what_is_listed():
    places = [*(ROOT / "packaging").glob("*.sh"), ROOT / ".github/workflows/release.yml", ROOT / ".github/workflows/mint-apps.yml"]
    calls = [(path.name, line.strip()) for path in places for line in path.read_text().replace("\\\n", " ").splitlines()
             if re.search(r"\bpip\"? install\b|\bpipx? run\b|\buvx?\b", line.split("#")[0])]
    assert len(calls) == 4, calls
    for path, line in calls:
        assert "-r " in line and ("--require-hashes" in line or "PIP_FLAGS[@]" in line), (path, line)
    build = (ROOT / "packaging/build_app.sh").read_text()
    assert re.search(r"^PIP_FLAGS=\(.*--require-hashes --only-binary=:all:\)$", build, re.M)
    assert "--no-build-isolation" in build                          # (else pip fetches PyAudio's build tools itself)


def test_the_certificate_is_never_where_libraries_are_installed():
    """An installer from PyPI ran beside the unlocked certificate, with a token that may write to the repository."""
    release = (ROOT / ".github/workflows/release.yml").read_text()
    build, publish = release.split("\njobs:\n")[1].split("\n  publish:\n")
    assert "build_app.sh" in build and "PHASE: app" in build and "secrets." not in build and "contents: write" not in build
    assert "sign_app.sh" in publish and "build_app.sh" not in publish and "MACOS_CERT_P12" in publish
    assert "pip" not in re.sub(r"#.*", "", (ROOT / ".github/workflows/mint-apps.yml").read_text())


def test_the_workflows_ask_for_little():
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        text = path.read_text()
        top = re.search(r"^permissions: *(.*)$", text, re.M)
        assert top and top[1] and "write" not in top[1].replace("deployments: write", "").replace("actions: write", ""), path.name
        for checkout in re.findall(r"uses: actions/checkout@.*\n(.*)", text):
            assert "persist-credentials: false" in checkout, path.name
        for action in re.findall(r"^[ -]*uses: (\S+)", text, re.M):
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), (path.name, action)


def test_the_mint_apps_are_published_without_any_library():
    import subprocess
    import sys
    done = subprocess.run([sys.executable, "-I", "-S", "-B", str(ROOT / "scripts/mint_apps.py"), "check"], cwd=ROOT,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "checked:" in done.stdout, done.stderr[-2000:]
