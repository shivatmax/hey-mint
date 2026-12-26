#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Post-build check for Hey Mint.app: import every library requirements.txt lists, with the app's own Python.

A shipped build once had no httpx ("No module named 'httpx'" - web_search failed for that user): pip had been run
with a requirements file that lacked it, and nothing ever imported it before the DMG was made. build_app.sh runs
this with the app's python, after the runtime was slimmed, and stops the build on any failure.

    python3 check_runtime.py REQUIREMENTS_FILE      (exit 0: all import; 1: what is missing; 2: a name not mapped)
"""
from __future__ import annotations

import importlib
import importlib.util
import re
import sys

# requirement name (lower case, - and _ the same) -> what the app imports from it at runtime
MODULES = {
    "google-genai": ["google.genai"],
    "httpx": ["httpx"],
    "pyaudio": ["pyaudio"],
    "pillow": ["PIL.Image"],
    "mss": ["mss"],
    "pyobjc-framework-cocoa": ["AppKit", "Foundation"],
    "pyobjc-framework-quartz": ["Quartz"],
    "pyobjc-framework-applicationservices": ["ApplicationServices"],
    "pyobjc-framework-eventkit": ["EventKit"],
    "pyobjc-framework-vision": ["Vision"],
    "pyobjc-framework-avfoundation": ["AVFoundation"],
    "onnxruntime": ["onnxruntime"],
    "numpy": ["numpy"],
    "kaldi-native-fbank": ["kaldi_native_fbank"],
    "openpyxl": ["openpyxl"],
    "anthropic": ["anthropic"],
    "cryptography": ["cryptography.fernet"],
    "transcribe-cpp": ["transcribe_cpp"],
}
# add-ons (mint/core/extras.py): in requirements.txt for a developer setup, never in the app
ON_DEMAND = {"anthropic"}
# installed with --no-deps (its dependencies are training code): it can't be imported, only found
FIND_ONLY = {"openwakeword": "openwakeword"}


def names(text: str) -> list[str]:
    found = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if line:
            found.append(re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].lower().replace("_", "-"))
    return found


def check(text: str, importer=importlib.import_module, finder=importlib.util.find_spec) -> tuple[list[str], list[str]]:
    """-> (what failed to import, requirement names that have no entry here)."""
    failed, unmapped = [], []
    for name in names(text):
        if name in ON_DEMAND:
            if finder(MODULES[name][0]) is not None:
                failed.append(f"{name}: in the app again (it is an add-on)")
        elif name in FIND_ONLY:
            if finder(FIND_ONLY[name]) is None:
                failed.append(f"{name}: not installed")
        elif name in MODULES:
            for module in MODULES[name]:
                try:
                    importer(module)
                except Exception as error:          # ImportError, or a library that fails while loading
                    failed.append(f"{module}: {type(error).__name__}: {error}")
        else:
            unmapped.append(name)
    return failed, unmapped


def main(argv: list[str]) -> int:
    with open(argv[1], encoding="utf-8") as fh:
        failed, unmapped = check(fh.read())
    for line in failed:
        print(f"MISSING in the app's Python - {line}", file=sys.stderr)
    for name in unmapped:
        print(f"requirements.txt lists {name}, which packaging/check_runtime.py does not know how to import: add it",
              file=sys.stderr)
    if failed:
        return 1
    return 2 if unmapped else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
