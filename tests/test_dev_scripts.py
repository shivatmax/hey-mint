# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The contributor scripts: scripts/dev_install.sh keeps the app's own code safe, scripts/release.sh refuses a
version that is not newer. Run in a sandbox HOME / folder with pgrep, open and gh stubbed (nothing real restarts)."""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stubs(tmp: Path) -> dict:
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    for name in ("pgrep", "open", "gh", "sleep"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / name).chmod(0o755)
    return {**os.environ, "HOME": str(tmp / "home"), "PATH": f"{bin_dir}:{os.environ['PATH']}"}


def test_dev_install_twice_then_undo_gives_back_the_apps_own_code(tmp_path):
    """Audit (6 Dec): the second run replaced the only backup with the first dev copy."""
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    (runtime / "shipped.py").write_text("the app's own code")
    script = ROOT / "scripts/dev_install.sh"
    for _ in range(2):
        subprocess.run([str(script)], env=env, check=True, capture_output=True)
    assert (runtime / "__init__.py").exists()                     # the checkout's code is in
    subprocess.run([str(script), "--undo"], env=env, check=True, capture_output=True)
    assert (runtime / "shipped.py").read_text() == "the app's own code"
    assert not (runtime / "__init__.py").exists()


def test_release_refuses_a_version_that_is_not_newer(tmp_path):
    env = _stubs(tmp_path)
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "mint").mkdir()
    shutil.copy(ROOT / "scripts/release.sh", repo / "scripts/release.sh")
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.9.5"\n')
    (repo / "mint/__init__.py").write_text('__version__ = "0.9.5"\n')
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- A fix.\n")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    for version in ("0.9.5", "0.9.4", "0.8.10"):
        run = subprocess.run(["bash", "scripts/release.sh", version], cwd=repo, env=env, capture_output=True, text=True)
        assert run.returncode == 1 and "not newer" in run.stderr, (version, run.stderr)
