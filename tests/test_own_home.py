# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""No test can reach the user's own files: the whole run has a home folder of its own (conftest.own_home)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(bool(os.environ.get("MINT_INTEGRATION")), reason="keeps the real home")


def test_this_run_has_a_home_of_its_own():
    real = Path(os.environ["MINT_TEST_REAL_HOME"])
    assert Path.home() != real and Path.home().is_relative_to("/private/tmp")


def test_mints_real_folders_are_not_what_any_module_points_at():
    from mint.tools import clipboard, tidy, undo
    real = os.environ["MINT_TEST_REAL_HOME"].rstrip("/") + "/Library"
    for path in (clipboard.STORE, tidy.JOURNALS, undo.JOURNAL):
        assert not str(path).startswith(real), path


def test_a_child_process_is_in_it_too():
    out = subprocess.run([sys.executable, "-c", "import pathlib; print(pathlib.Path.home())"], capture_output=True, text=True)
    assert out.stdout.strip() == str(Path.home())


@pytest.mark.parametrize("path", ["Library/Application Support/Mint/shelf.json", ".claude/mint-statusline.sh"])
def test_a_file_written_to_the_runs_home_fails_the_run(tmp_path, path):
    """The guard still sees a path nobody redirected, though it now does no harm."""
    tests = Path(__file__).parent
    probe = tmp_path / "test_leak.py"
    probe.write_text("from pathlib import Path\n\n\ndef test_leaks():\n"
                     f"    f = Path.home() / {path!r}\n"
                     "    f.parent.mkdir(parents=True, exist_ok=True)\n    f.write_text('x')\n")
    env = {k: v for k, v in os.environ.items() if k not in ("MINT_TEST_REAL_HOME", "MINT_GUARD_LOG") and
           not k.startswith("PYTEST_")}                                   # a run of its own, with its own home
    env["PYTHONPATH"] = f"{tests}{os.pathsep}{tests.parent}"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest", str(probe)],
                          capture_output=True, text=True, env=env, cwd=tmp_path, timeout=120)
    assert done.returncode == 1 and "real file changed" in done.stdout and Path(path).name in done.stdout, done.stdout[-600:]
