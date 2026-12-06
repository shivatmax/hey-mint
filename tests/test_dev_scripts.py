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


def _release_repo(tmp_path, local="0.9.5", remote="0.9.5") -> Path:
    """A clone whose origin/main is at `remote` while its own files say `local`."""
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    (repo / "scripts").mkdir()
    (repo / "mint").mkdir()
    shutil.copy(ROOT / "scripts/release.sh", repo / "scripts/release.sh")
    for version in (remote, local):
        (repo / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        (repo / "mint/__init__.py").write_text(f'__version__ = "{version}"\n')
        (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- A fix.\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", version, "--allow-empty"], check=True)
        if version == remote:
            subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    return repo


def _release(repo, env, *args):
    return subprocess.run(["bash", "scripts/release.sh", *args], cwd=repo, env=env, capture_output=True, text=True)


def test_release_refuses_a_version_that_is_not_newer(tmp_path):
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    for version in ("0.9.5", "0.9.4", "0.8.10"):
        run = _release(repo, env, version)
        assert run.returncode == 1 and "not newer" in run.stderr, (version, run.stderr)


def test_release_compares_with_githubs_main_not_the_local_files(tmp_path):
    """Re-audit (6 Dec): a clone still at 0.9.5 could open a second "Release 0.9.6" after 0.9.6 was released."""
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path, local="0.9.5", remote="0.9.6")
    run = _release(repo, env, "0.9.6")
    assert run.returncode == 1 and "not newer than 0.9.6" in run.stderr, run.stderr


def test_a_failed_release_goes_back_to_the_branch_it_started_on(tmp_path):
    env = _stubs(tmp_path)
    (tmp_path / "bin" / "gh").write_text("#!/bin/sh\nexit 1\n")     # GitHub refuses the pull request
    repo = _release_repo(tmp_path)
    run = _release(repo, env, "0.9.7")
    assert run.returncode != 0
    branch = subprocess.run(["git", "-C", str(repo), "branch", "--show-current"], capture_output=True, text=True)
    assert branch.stdout.strip() == "main"


def test_undo_after_an_app_update_keeps_the_update(tmp_path):
    """Re-audit (6 Dec): the app's updater replaces mint/ (and the marker); --undo then put old code back."""
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    (runtime / "shipped.py").write_text("v1")
    script = ROOT / "scripts/dev_install.sh"
    subprocess.run([str(script)], env=env, check=True, capture_output=True)
    shutil.rmtree(runtime)                                           # the app updates itself to v2
    runtime.mkdir()
    (runtime / "shipped.py").write_text("v2")
    run = subprocess.run([str(script), "--undo"], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and (runtime / "shipped.py").read_text() == "v2"
