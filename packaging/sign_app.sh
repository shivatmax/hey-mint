#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# The second half of packaging/build_app.sh, which runs it: signs "dist/Hey Mint.app" and makes the DMG, its .sha256
# and latest.json. The variables (SIGN_IDENTITY, SIGN_KEYCHAIN, SIGN_TIMESTAMP, NOTARY_PROFILE) are explained there.
# On its own it needs only the app that PHASE=app packaging/build_app.sh left: nothing of the app is installed or run.
set -euo pipefail
trap 'echo "sign_app.sh failed at line $LINENO: $BASH_COMMAND" >&2' ERR
cd "$(dirname "$0")/.."
ROOT="$PWD"
DIST="$ROOT/dist"
APP="$DIST/Hey Mint.app"
RES="$APP/Contents/Resources"
IDENTIFIER="io.github.shivatmax.heymint"
MAX_DMG_MB=62             # size budget, millions of bytes (see MAX_APP_MB in build_app.sh)
[[ -d "$APP" ]] || { echo "no $APP: run packaging/build_app.sh" >&2; exit 1; }
VERSION="$(plutil -extract CFBundleShortVersionString raw -o - "$APP/Contents/Info.plist")"
MIN_MACOS="$(plutil -extract LSMinimumSystemVersion raw -o - "$APP/Contents/Info.plist")"
source "$ROOT/packaging/tools.sh"

# --- signing ------------------------------------------------------------------------------
# Every executable and library inside is signed first, then the app. With a certificate (a
# Developer ID, or the self-signed release one) the hardened runtime is on, with the exceptions
# an embedded Python needs (entitlements.plist; checked with the self-signed one: PyObjC, numpy,
# onnxruntime and PyAudio all load).
ENTITLEMENTS="$ROOT/packaging/entitlements.plist"
IDENTITY="${SIGN_IDENTITY:--}"
sign_flags=(--force --sign "$IDENTITY")
[[ -n "${SIGN_KEYCHAIN:-}" ]] && sign_flags+=(--keychain "$SIGN_KEYCHAIN")
if [[ "$IDENTITY" != "-" ]]; then
  sign_flags+=(--options runtime --entitlements "$ENTITLEMENTS")
  [[ "${SIGN_TIMESTAMP:-1}" == 0 ]] && sign_flags+=(--timestamp=none) || sign_flags+=(--timestamp)
fi
echo "Signing ($([[ "$IDENTITY" == "-" ]] && echo ad-hoc || echo "$IDENTITY"))…"
while IFS= read -r -d '' file; do
  if file -b "$file" | grep -q "Mach-O"; then codesign "${sign_flags[@]}" "$file" 2>/dev/null; fi
done < <(find "$RES" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0)
codesign "${sign_flags[@]}" --identifier "$IDENTIFIER.mintengine" "$APP/Contents/MacOS/MintEngine"
codesign "${sign_flags[@]}" --identifier "$IDENTIFIER.mintrecorder" "$APP/Contents/MacOS/MintRecorder"
codesign "${sign_flags[@]}" --identifier "$IDENTIFIER.mintscreen" "$APP/Contents/MacOS/MintScreen"
codesign "${sign_flags[@]}" --identifier "$IDENTIFIER.mintopener" "$APP/Contents/MacOS/MintOpener"
codesign "${sign_flags[@]}" "$APP"
codesign --verify --deep --strict "$APP"
# What macOS keys the permissions on: the same line in every release means they carry over.
codesign -d -r- "$APP" 2>&1 | sed -n 's/^designated => /Designated requirement: /p'

# --- the DMG --------------------------------------------------------------------------------
# A window with the app, an arrow to Applications and what to do if macOS blocks the app (packaging/dmg/,
# drawn by make_dmg_background.py; laid out by dmg_settings.py through dmgbuild, which writes the window's
# .DS_Store itself, so no Finder is needed on the build Mac). If dmgbuild is unavailable, a plain DMG.
DMG="$DIST/Hey-Mint-$VERSION-arm64.dmg"
STAGE="$ROOT/build/dmg"
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/Hey Mint.app"
cat > "$STAGE/Get the install command.webloc" <<'WEBLOC'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>URL</key><string>https://hey-mint.pages.dev/docs#install</string></dict></plist>
WEBLOC
install_tools || echo "couldn't get dmgbuild" >&2
if [[ -x "$TOOLS/bin/dmgbuild" ]] && "$TOOLS/bin/dmgbuild" -s "$ROOT/packaging/dmg_settings.py" \
     -D app="$STAGE/Hey Mint.app" -D link="$STAGE/Get the install command.webloc" \
     -D background="$ROOT/packaging/dmg/background.png" -D icon="$RES/Mint.icns" "Hey Mint" "$DMG" >/dev/null 2>&1; then
  echo "DMG with the drag-to-Applications window."
else
  echo "dmgbuild failed or is missing: making a plain DMG." >&2
  rm -f "$DMG"
  ln -s /Applications "$STAGE/Applications"
  hdiutil create -quiet -volname "Hey Mint" -srcfolder "$STAGE" -ov -format ULMO "$DMG"
fi
# The disk image itself is signed only when it will be notarized (Developer ID). A DMG signed by anyone else -
# the free self-signed release certificate included - is what macOS Sequoia and later refuse to open ("Apple could
# not verify 'Hey-Mint-….dmg' is free of malware"), before the app inside is even seen; an unsigned DMG simply
# opens (tested 7 Oct 2026 on macOS 26: a quarantined unsigned DMG mounted through Finder with no prompt), and
# macOS asks once, for the app. The app inside is signed either way.
if [[ "$IDENTITY" == "Developer ID Application:"* && -n "${NOTARY_PROFILE:-}" ]]; then
  dmg_flags=(--force --sign "$IDENTITY")
  [[ -n "${SIGN_KEYCHAIN:-}" ]] && dmg_flags+=(--keychain "$SIGN_KEYCHAIN")
  [[ "${SIGN_TIMESTAMP:-1}" == 0 ]] && dmg_flags+=(--timestamp=none) || dmg_flags+=(--timestamp)
  codesign "${dmg_flags[@]}" "$DMG"
fi
# Only a Developer ID can be notarized; a self-signed release skips it.
if [[ -n "${NOTARY_PROFILE:-}" && "$IDENTITY" == "Developer ID Application:"* ]]; then
  echo "Notarizing…"
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
dmg_mb=$(( $(stat -f %z "$DMG") / 1000000 ))
echo "DMG: ${dmg_mb} MB (budget ${MAX_DMG_MB})"
(( dmg_mb <= MAX_DMG_MB )) || { echo "the DMG is over its size budget" >&2; rm -f "$DMG"; exit 1; }
(cd "$DIST" && shasum -a 256 "$(basename "$DMG")") | tee "$DMG.sha256"
# The app in dist/ and the DMG staging copy are build outputs, not apps to open: keep them out of Launchpad and
# Spotlight (they showed up as extra "Hey Mint"s beside the installed one, 8 Oct).
LSREGISTER=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
for built in "$APP" "$STAGE/Hey Mint.app"; do "$LSREGISTER" -u "$built" >/dev/null 2>&1 || true; done
rm -rf "$STAGE"

# latest.json: what the app's updater (mint/app/updater.py) reads from the release.
python3 -B - "$DMG" "$VERSION" "$MIN_MACOS" "$DIST/latest.json" <<'PY'
import hashlib, json, os, re, sys
dmg, version, min_macos, out = sys.argv[1:5]
digest = hashlib.sha256()
with open(dmg, "rb") as f:
    for block in iter(lambda: f.read(1 << 20), b""):
        digest.update(block)
notes = ""
if os.path.exists("CHANGELOG.md"):
    # This version's section of CHANGELOG.md ("## 0.2.0 (date)" up to the next "## ").
    found = re.search(rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", open("CHANGELOG.md").read(), re.M | re.S)
    notes = found.group(1).strip()[:4000] if found else ""
json.dump({"version": version, "dmg": os.path.basename(dmg), "sha256": digest.hexdigest(),
           "size": os.path.getsize(dmg), "notes": notes, "min_macos": min_macos, "arch": "arm64"},
          open(out, "w"), indent=2)
PY
du -sh "$APP" "$DMG"
