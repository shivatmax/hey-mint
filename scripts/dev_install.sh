#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Try your checkout in the installed app (the downloaded "Hey Mint.app"): copies mint/ over the app's
# runtime copy, keeping a backup, then restarts Mint. Updating the app later replaces it again.
#
#   scripts/dev_install.sh            copy and restart
#   scripts/dev_install.sh --undo     put the last backup back
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="$HOME/Library/Application Support/Hey Mint"
[[ -d "$RUNTIME/mint" ]] || { echo "No installed Hey Mint at $RUNTIME (install the app first, or use make run)." >&2; exit 1; }
BACKUP="$RUNTIME/mint.backup"
if [[ "${1:-}" == "--undo" ]]; then
  [[ -d "$BACKUP" ]] || { echo "No backup to restore." >&2; exit 1; }
  rm -rf "$RUNTIME/mint" && mv "$BACKUP" "$RUNTIME/mint"
  echo "Restored the backup."
else
  rm -rf "$BACKUP" && cp -R "$RUNTIME/mint" "$BACKUP"
  rsync -a --delete --exclude '__pycache__' mint/ "$RUNTIME/mint/"
  echo "Copied mint/ into $RUNTIME/mint (backup: mint.backup)."
fi
# Restart: exact process matches only. A broad "-m mint" pattern would also kill other shells and
# mint.chrome_bridge (it holds the browser connection the user allowed).
pids="$(pgrep -f 'Hey Mint.app/Contents/MacOS/Mint$' || true) $(pgrep -f 'Hey Mint/.venv/bin/python -m mint --hands-free$' || true) $(pgrep -f 'Hey Mint/.venv/bin/python -m mint.app.lite$' || true)"
[[ -n "${pids// /}" ]] && kill $pids 2>/dev/null || true
sleep 1
open -g "/Applications/Hey Mint.app" 2>/dev/null || open -g -a "Hey Mint"
echo "Restarted Hey Mint."
