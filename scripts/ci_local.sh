#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Everything GitHub's CI checks, on this Mac, before you push: so a pull request goes up once, green.
#
#   make ci                                 all of it, on the Python that Mint.app ships with (about 5 minutes)
#   make ci PYTHONS="3.11 3.12 3.13"        the tests on every supported Python too: GitHub does that for each pull request
#
# Same steps as .github/workflows/ci.yml: licence headers, no personal or local-only files, ruff, the Swift
# builds, then the tests (parallel, then the timing tests alone) in UTC like the runner. Stricter than CI in one
# way: no retries, so a flaky test shows up here first. Looser in another: one Python by default, so something that fails
# only on 3.11 or 3.13 shows up on GitHub. Each Python gets its own venv in .ci/ (made with uv once).
set -uo pipefail
cd "$(dirname "$0")/.."
PYTHONS="${PYTHONS:-3.12}"
failed=()
step() { echo; echo "== $*"; }
fail() { failed+=("$1"); echo "!! FAILED: $1"; }

untracked="$(git ls-files --others --exclude-standard)"
if [[ -n "$untracked" ]]; then
  echo "Note: not added to git yet (CI will not see these; git add them if the change needs them):"
  echo "$untracked" | sed 's/^/  /'
fi

step "Licence header in every source file"
python3 scripts/spdx_headers.py --check || fail "licence headers"

step "No secrets or personal files tracked"
if git ls-files | grep -E '(^|/)(\.env|custom\.json|settings\.json|agents\.json|history\.jsonl|memory\.md)$'; then
  fail "personal files tracked"
fi

step "No tracked file that .gitignore marks as local-only"
ignored="$(git ls-files -ci --exclude-standard)"
[[ -z "$ignored" ]] || { echo "$ignored"; fail "ignored files tracked"; }

step "Swift builds (screen-control engine, meeting recorder, screen recorder, opener)"
(cd launcher/engine && swift build -c release >/tmp/mint-ci-engine.log 2>&1) || fail "engine build (/tmp/mint-ci-engine.log)"
swiftc -O launcher/recorder/*.swift launcher/ear/PlainMic.swift -o /tmp/MintRecorder -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist \
  -Xlinker launcher/recorder/Info.plist || fail "recorder build"
swiftc -O launcher/screenrec/*.swift -o /tmp/MintScreen -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist \
  -Xlinker launcher/screenrec/Info.plist || fail "screen recorder build"
swiftc -O launcher/opener/main.swift -o /tmp/MintOpener || fail "opener build"
step "Mint apps (check and build)"
.venv/bin/python scripts/mint_apps.py build || fail "Mint apps"

for version in $PYTHONS; do
  venv=".ci/$version"
  py="$venv/bin/python"
  step "Python $version: environment ($venv)"
  # (re)built when missing, when requirements.txt changed, or once a day so pytest/ruff match what CI installs
  if [[ ! -x "$py" ]] || [[ requirements.txt -nt "$venv/.ready" ]] || [[ -n "$(find "$venv/.ready" -mtime +0 2>/dev/null)" ]]; then
    command -v uv >/dev/null || { fail "uv is needed for the per-version venvs (brew install uv)"; continue; }
    uv venv -q --allow-existing -p "$version" "$venv" && \
      uv pip install -q -U -p "$py" -r requirements.txt pytest pytest-xdist ruff && \
      "$py" scripts/fetch_wake_models.py >/dev/null && touch "$venv/.ready" || { fail "Python $version setup"; continue; }
  fi
  step "Python $version: ruff"
  "$py" -m ruff check mint tests scripts guide || fail "ruff ($version)"
  step "Python $version: tests (parallel, then the timing tests alone; UTC like the runner)"
  log=".ci/pytest-$version.log"
  # As on the runner: UTC, no integration checks switched on from this shell, and an empty home folder - like a
  # fresh runner, and so neither a running Hey Mint nor your own files can change the result (or be changed).
  # (the tests make one of their own inside the run as well, and their real-file guard watches both)
  home="$(mktemp -d /tmp/mint-ci-home.XXXXXX)" && home="$(cd "$home" && pwd -P)" || home=""   # /tmp is a link
  if [[ "$home" != /private/tmp/mint-ci-home.* || ! -d "$home" ]]; then     # never a home (or rm -rf) elsewhere
    fail "could not make a temporary home folder"; continue
  fi
  trap 'rm -rf "$home"' EXIT INT TERM            # also on Ctrl-C (only ever this checked /private/tmp folder)
  mkdir -p "$home/Desktop" "$home/Documents" "$home/Downloads" "$home/Library/Preferences" \
    "$home/Library/Application Support"                                   # what a runner's home already has
  run=(env -u MINT_INTEGRATION TZ=UTC HOME="$home" "$py" -m pytest -rfE -q -p no:cacheprovider)
  "${run[@]}" -n auto --dist loadfile -m "not serial" > "$log" 2>&1; first=$?
  "${run[@]}" -m serial >> "$log" 2>&1; second=$?
  rm -rf "$home"; trap - EXIT INT TERM
  grep -E "^(FAILED|ERROR) |^!! " "$log" | head -20
  if [[ $first -ne 0 || $second -ne 0 ]]; then
    grep -qE "^(FAILED|ERROR) |^!! " "$log" || tail -20 "$log"        # a crash lists no test: show how it ended
    fail "tests on $version (see $log)"
  fi
done

echo
if (( ${#failed[@]} )); then
  echo "Not ready to push:"; printf '  - %s\n' "${failed[@]}"; exit 1
fi
echo "All CI checks pass locally. Ready to push."
