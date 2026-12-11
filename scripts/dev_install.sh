#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Try your checkout in the installed app (the downloaded "Hey Mint.app"): copies mint/ over the app's
# runtime copy, keeping a backup, then restarts Mint. Updating the app later replaces it again.
#
#   scripts/dev_install.sh            copy and restart
#   scripts/dev_install.sh --undo     put the app's own code back
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="$HOME/Library/Application Support/Hey Mint"
[[ -d "$RUNTIME/mint" ]] || { echo "No installed Hey Mint at $RUNTIME (install the app first, or use make run)." >&2; exit 1; }
BACKUP="$RUNTIME/mint.backup"
MARK="$RUNTIME/mint/.dev-install"            # this copy came from a checkout, not from the app
if [[ "${1:-}" == "--undo" ]]; then
  [[ -d "$BACKUP" ]] || { echo "No backup to restore." >&2; exit 1; }
  if [[ ! -f "$MARK" ]]; then                # the app updated itself since: its code is newer than the backup
    rm -rf "$BACKUP"
    echo "The installed code is not a dev copy any more (the app has updated): nothing to undo." >&2; exit 1
  fi
  rm -rf "$RUNTIME/mint" && mv "$BACKUP" "$RUNTIME/mint"
  echo "Restored the app's own code."
else
  # Back up only the app's own code: a second dev install must not replace it with the first one.
  if [[ ! -f "$MARK" ]]; then
    rm -rf "$BACKUP" && cp -R "$RUNTIME/mint" "$BACKUP"
  fi
  date > "$MARK"                             # before copying: a copy cut short can still be undone
  rsync -a --exclude '__pycache__' mint/ "$RUNTIME/mint/"
  date > "$MARK"
  echo "Copied mint/ into $RUNTIME/mint (the app's own code is in mint.backup)."
fi
# Restart: exact process matches only. A broad "-m mint" pattern would also kill other shells and
# mint.chrome_bridge (it holds the browser connection the user allowed).
# SIGTERM, then wait up to 5 s for them to stop by themselves (the Ear stops Lite and Mint and logs "stopping"), so an
# install is told apart from a crash in the logs. Nothing is hard-killed: one that is still there after 5 s is left.
pids="$(pgrep -f 'Hey Mint.app/Contents/MacOS/Mint$' || true) $(pgrep -f 'Hey Mint/.venv/bin/python -m mint --hands-free$' || true) $(pgrep -f 'Hey Mint/.venv/bin/python -m mint.app.lite$' || true)"
if [[ -n "${pids// /}" ]]; then
  kill -TERM $pids 2>/dev/null || true
  for _ in $(seq 1 50); do                   # 50 x 0.1 s
    alive=0
    for p in $pids; do kill -0 "$p" 2>/dev/null && alive=1; done
    [[ $alive == 0 ]] && break
    sleep 0.1
  done
  [[ $alive == 0 ]] || echo "Some of Hey Mint was still stopping after 5 s; waiting for the app itself to quit." >&2
fi
# `open` while the old app is still quitting hands the launch to that dying app, and nothing comes back: wait (up to
# 20 s more) for the app itself to be gone, then open; and check it really started.
for _ in $(seq 1 200); do
  pgrep -f 'Hey Mint.app/Contents/MacOS/Mint$' >/dev/null || break
  sleep 0.1
done
open -g "/Applications/Hey Mint.app" 2>/dev/null || open -g -a "Hey Mint"
for _ in $(seq 1 100); do                    # up to 10 s for the new app to appear
  pgrep -f 'Hey Mint.app/Contents/MacOS/Mint$' >/dev/null && break
  sleep 0.1
done
if pgrep -f 'Hey Mint.app/Contents/MacOS/Mint$' >/dev/null; then
  echo "Restarted Hey Mint."
else
  echo "Hey Mint did not start: open it from Applications." >&2; exit 1
fi
