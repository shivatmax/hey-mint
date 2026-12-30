#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Writes the exact version and sha256 of every library a release is made of, so nobody can slip another file into
# the app through PyPI. The build (packaging/build_app.sh) and the video add-on install nothing that isn't listed.
#
#   scripts/lock_deps.sh                      after a change to requirements.txt or mint/core/extras.py:
#                                             adds what is new, keeps every version that still fits
#   scripts/lock_deps.sh --upgrade            the newest version of everything (then build, try and test the app)
#   scripts/lock_deps.sh --upgrade-package yt-dlp       only this one
#   scripts/lock_deps.sh --video              only the video add-on, all of it to the newest: sites change often and
#                                             yt-dlp has to keep up, so run this before a release
#
#   packaging/locks/app.txt             requirements.txt and the Claude add-on, for the app's Python
#   packaging/locks/openwakeword.txt    installed without its dependencies (packaging/build_app.sh)
#   packaging/locks/pyaudio-build.txt   what compiles PyAudio, the only library that comes as source
#   packaging/locks/tools.txt           what the build itself runs: delocate and dmgbuild
#   mint/core/video-addon.lock.txt      the video add-on (it ships in the app: extras.py installs from it)
#
# Needs uv (brew install uv).
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "Install uv first: brew install uv" >&2; exit 1; }
ONLY_VIDEO=""
if [[ "${1:-}" == "--video" ]]; then ONLY_VIDEO=1; shift; set -- --upgrade "$@"; fi
LOCKS=packaging/locks
mkdir -p "$LOCKS"
# The oldest macOS the app runs on decides which wheels fit (without this uv picks for macOS 13, with older libraries).
export MACOSX_DEPLOYMENT_TARGET=14.0

lock() {          # lock FILE "what it is" [uv options]    (requirements on stdin)
  local file="$1" title="$2" made
  shift 2
  made="$(mktemp "$file.XXXXXX")"
  if [[ -f "$file" ]]; then cat "$file" > "$made"; fi                # uv keeps the versions it finds there
  uv pip compile --quiet --no-config --default-index https://pypi.org/simple --generate-hashes --no-header --no-annotate \
    "$@" -o "$made" - >/dev/null || { rm -f "$made"; echo "$file: not changed" >&2; exit 1; }
  { echo "# $title"; echo "# Written by scripts/lock_deps.sh: don't edit by hand."; cat "$made"; } > "$made.2"
  chmod 644 "$made.2"
  mv "$made.2" "$file"
  rm -f "$made"
  echo "$file: $(grep -cE '^[A-Za-z0-9]' "$file") packages"
}
APP=(--python-version 3.12 --python-platform aarch64-apple-darwin)      # the app's own Python (PY_VERSION in build_app.sh)
spec() { PYTHONPATH="$PWD" python3 -B -c "from mint.core import extras; print('\n'.join(extras.$1.specs))"; }

if [[ -z "$ONLY_VIDEO" ]]; then
  { grep -v -E '^[[:space:]]*(openwakeword|anthropic)' requirements.txt; spec CLAUDE_SDK; } \
    | lock "$LOCKS/app.txt" "The libraries in Hey Mint.app" "${APP[@]}" "$@"
  grep -E '^[[:space:]]*openwakeword' requirements.txt \
    | lock "$LOCKS/openwakeword.txt" "openWakeWord, installed without its dependencies" --no-deps "${APP[@]}" "$@"
  printf 'setuptools\nwheel\n' | lock "$LOCKS/pyaudio-build.txt" "What compiles PyAudio" "${APP[@]}" "$@"
  printf 'delocate\ndmgbuild\n' \
    | lock "$LOCKS/tools.txt" "What packaging/build_app.sh runs (any Python 3.11 or newer)" --universal --python-version 3.11 "$@"
fi
# (--universal: a developer's Mint runs on their own Python, 3.11 or newer)
spec VIDEO | lock mint/core/video-addon.lock.txt "The video add-on, fetched the first time a video is downloaded" \
  --universal --python-version 3.11 "$@"
