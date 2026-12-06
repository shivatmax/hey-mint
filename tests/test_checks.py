# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Runs the check scripts in tests/checks. Each prints PASS/FAIL lines and exits non-zero on failure."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

CHECKS = Path(__file__).parent / "checks"


# The check scripts run in a child process: loaded through the system guard (system_guard.py), so a script that
# reaches for `open`, osascript, kill ... fails instead of acting on the real Mac.
_GUARDED = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); import system_guard; system_guard.install(); "
            "script = sys.argv[2]; sys.argv = sys.argv[2:]; runpy.run_path(script, run_name='__main__')")


def run(name: str) -> None:
    result = subprocess.run([sys.executable, "-c", _GUARDED, str(Path(__file__).parent), str(CHECKS / f"{name}.py")],
                            capture_output=True, text=True, timeout=600)
    # The failing lines first: CI shows only the start of the message as the error.
    failed = [line.strip() for line in result.stdout.splitlines() if "FAIL" in line]
    crash = [line.strip() for line in result.stderr.splitlines() if line.strip()][-3:]
    last = [line.strip() for line in result.stdout.splitlines() if line.strip()][-2:]
    assert result.returncode == 0, (" | ".join(failed[:8] or crash or last) + f" (exit {result.returncode})\n"
                                    + result.stdout[-3000:] + result.stderr[-2000:])


def test_autopilot():
    """When Mint keeps going on a multi-part request, and when it must stop."""
    run("autopilot")


def test_undo():
    """The undo journal: record, undo, redo, refusals, expiry (fake inverses, a temporary journal)."""
    run("undo")


@pytest.mark.skipif(sys.platform != "darwin", reason="hdiutil and codesign are macOS tools")
def test_updater():
    """Updates: versions, release checks, and in-place swaps of a dummy app (signatures, refusals)."""
    run("updater")


def _wake_models() -> bool:
    """openWakeWord's feature models are downloaded by install.sh, not by pip."""
    if importlib.util.find_spec("tqdm") is None:     # openwakeword imports it: without it the check dies on import
        return False
    spec = importlib.util.find_spec("openwakeword")
    if spec is None or not spec.origin:
        return False
    models = Path(spec.origin).parent / "resources" / "models"
    return (models / "melspectrogram.onnx").exists() and (models / "embedding_model.onnx").exists()


@pytest.mark.skipif(not _wake_models(), reason="openWakeWord's feature models or its tqdm dependency are missing "
                    "(./install.sh fetches the models; pip install tqdm)")
def test_wake_word_features():
    """The light-weight wake word features match openWakeWord exactly."""
    run("wake_features")


@pytest.mark.skipif(not os.environ.get("MINT_INTEGRATION"), reason="set MINT_INTEGRATION=1 (network, AppleScript)")
def test_harness_tools():
    """Files, guards, browser helpers, AppleScript and web tools, without the screen."""
    run("harness")
