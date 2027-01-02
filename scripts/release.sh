#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Releases go through a pull request like any other change (maintainers only).
#
#   scripts/release.sh 0.9.6          bump the version, turn CHANGELOG "Unreleased" into 0.9.6, open a
#                                     release pull request (squash-merges itself once CI passes)
#   scripts/release.sh --tag 0.9.6    after it merged: tag GitHub's main (never a local commit); GitHub
#                                     builds the DMG and publishes the
#                                     release (about 5 minutes)
set -euo pipefail
cd "$(dirname "$0")/.."
TAG_ONLY=""
if [[ "${1:-}" == "--tag" ]]; then TAG_ONLY=1; shift; fi
VERSION="${1:-}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: scripts/release.sh [--tag] 0.9.6" >&2; exit 1; }
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null || git ls-remote --exit-code --tags origin "v$VERSION" >/dev/null 2>&1; then
  echo "v$VERSION already exists" >&2; exit 1
fi
[[ -z "$(git status --porcelain)" ]] || { echo "Commit or stash your changes first." >&2; exit 1; }
git fetch -q origin main
# Compare with GitHub's main (what the release branch starts from), not this checkout's files.
CURRENT="$( (git show origin/main:pyproject.toml 2>/dev/null || true) | sed -n 's/^version = "\([0-9]*\.[0-9]*\.[0-9]*\)"$/\1/p' | head -1)"
[[ -n "$CURRENT" ]] || { echo "Cannot read the version (x.y.z) in origin/main's pyproject.toml" >&2; exit 1; }
if [[ -z "$TAG_ONLY" ]] && ! python3 -c "import sys; v=lambda s: tuple(map(int, s.split('.'))); sys.exit(v(sys.argv[1]) <= v(sys.argv[2]))" "$VERSION" "$CURRENT"; then
  echo "$VERSION is not newer than $CURRENT (origin/main)" >&2; exit 1
fi

if [[ -n "$TAG_ONLY" ]]; then
  # Tags the merged release commit on GitHub's main ("Release X.Y.Z", squash-merged), never a local commit and
  # never a later merge; the checkout is not touched.
  [[ "$CURRENT" == "$VERSION" ]] || { echo "origin/main is at $CURRENT, not $VERSION: merge the release pull request first" >&2; exit 1; }
  COMMIT="$(git log --first-parent origin/main --format='%H %s' | grep -m1 -E "^[0-9a-f]+ Release ${VERSION//./\\.}( \(#[0-9]+\))?$" | cut -d' ' -f1 || true)"
  [[ -n "$COMMIT" ]] || { echo "No \"Release $VERSION\" commit on origin/main to tag." >&2; exit 1; }
  git tag -a "v$VERSION" -m "Hey Mint $VERSION" "$COMMIT"
  if ! git push -q origin "refs/tags/v$VERSION"; then
    git tag -d "v$VERSION" >/dev/null               # only the tag this run just made
    echo "GitHub refused the tag v$VERSION; nothing was tagged." >&2; exit 1
  fi
  echo "Tagged v$VERSION at ${COMMIT:0:7}: https://github.com/shivatmax/hey-mint/actions/workflows/release.yml"
  exit 0
fi

BRANCH="release/v$VERSION"
if git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null; then
  echo "A local $BRANCH is left from an earlier try: delete it (git branch -D $BRANCH) and run again." >&2; exit 1
fi
if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  echo "$BRANCH is already on GitHub (an open release pull request?): finish or close that one first." >&2; exit 1
fi
START="$(git symbolic-ref -q --short HEAD || git rev-parse HEAD)"     # a branch, or a detached commit
PUSHED=""
OPENED=""
finish() {
  # Back where you were. If a step failed before the release pull request was opened, drop the half-made
  # release (this script's own edits and branch, here and on GitHub), so the next try starts clean.
  if [[ -z "$OPENED" ]]; then
    git checkout -q -f "$START" && git branch -q -D "$BRANCH" 2>/dev/null
    if [[ -n "$PUSHED" ]]; then                # only a branch this run pushed itself
      git push -q origin --delete "$BRANCH" 2>/dev/null || true
    fi
  else
    git checkout -q "$START"
  fi
}
trap finish EXIT
git checkout -q -b "$BRANCH" origin/main
sed -i '' "s/^version = \".*\"/version = \"$VERSION\"/" pyproject.toml
sed -i '' "s/^__version__ = \".*\"/__version__ = \"$VERSION\"/" mint/__init__.py
python3 - "$VERSION" <<'PY'
import datetime, re, sys
version = sys.argv[1]
text = open("CHANGELOG.md").read()
heading = f"## {version} ({datetime.date.today().isoformat()})"
unreleased = re.search(r"^## Unreleased[ \t]*$", text, re.M)
if unreleased:
    # The notes gathered under "Unreleased" become this version's; a fresh, empty "Unreleased" stays on top.
    text = text[:unreleased.start()] + f"## Unreleased\n\n{heading}" + text[unreleased.end():]
elif re.search(r"^#+ *Unreleased", text, re.M | re.I):
    sys.exit('CHANGELOG.md has an "Unreleased" heading this script does not recognise: make it "## Unreleased"')
elif "# Changelog\n\n" in text:
    text = text.replace("# Changelog\n\n", f"# Changelog\n\n## Unreleased\n\n{heading}\n\n- Updates and fixes.\n\n", 1)
open("CHANGELOG.md", "w").write(text)
PY
grep -q "^## $VERSION (" CHANGELOG.md || { echo "Could not add $VERSION to CHANGELOG.md (no \"# Changelog\" or \"## Unreleased\" heading)" >&2; exit 1; }
# The website's "What's new" lists the releases in CHANGELOG.md, and a test compares the two.
if [[ -f guide/build.py ]]; then
  [[ -x .venv/bin/python ]] || { echo "No Python environment here to rebuild the website with: run \`make setup\` first" >&2; exit 1; }
  .venv/bin/python guide/build.py >/dev/null || { echo "Could not rebuild the website (make guide)" >&2; exit 1; }
fi
git commit -q -am "Release $VERSION"
git push -q -u origin "$BRANCH"
PUSHED=1
gh pr create --base main --head "$BRANCH" --title "Release $VERSION" \
  --body "Version bump and changelog for $VERSION. After it merges: \`scripts/release.sh --tag $VERSION\`."
OPENED=1
if gh pr merge "$BRANCH" --squash --auto; then
  echo "Release pull request opened; it merges once CI passes. Then: scripts/release.sh --tag $VERSION"
  echo "(The local $BRANCH can go after it merges: git branch -D $BRANCH)"
else
  echo "The release pull request is open, but auto-merge could not be turned on: merge it on GitHub once CI passes."
  echo "Then: scripts/release.sh --tag $VERSION"
fi
