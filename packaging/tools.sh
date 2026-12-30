# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# For build_app.sh and sign_app.sh (they `source` it, with $ROOT set): the two programs the build itself uses, delocate
# and dmgbuild, in build/tools. Exactly the files in packaging/locks/tools.txt; fetched again when that list changes.
TOOLS="$ROOT/build/tools"
install_tools() {
  local list="$ROOT/packaging/locks/tools.txt"
  if [[ -x "$TOOLS/bin/delocate-path" && -x "$TOOLS/bin/dmgbuild" ]] && cmp -s "$list" "$TOOLS/.lock.txt"; then return 0; fi
  rm -rf "$TOOLS"
  python3 -m venv "$TOOLS" || return 1
  "$TOOLS/bin/pip" install --quiet --disable-pip-version-check --no-deps --require-hashes --only-binary=:all: -r "$list" || return 1
  cp "$list" "$TOOLS/.lock.txt"
}
