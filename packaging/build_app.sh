#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# Build "Hey Mint.app" for Apple silicon with everything inside it (Python, libraries,
# models, Mint's code), and a DMG to share. No Xcode or Homebrew needed by the people
# who download it.
#
#   packaging/build_app.sh                 # ad-hoc signed (users approve it once in System Settings)
#   SIGN_IDENTITY=<SHA-1 or name> packaging/build_app.sh
#       the self-signed "Hey Mint Release" certificate (packaging/make_release_cert.sh): every
#       release has the same designated requirement, so updates keep macOS permissions
#   SIGN_IDENTITY="Developer ID Application: …" packaging/build_app.sh
#   … plus NOTARY_PROFILE=<keychain profile from `xcrun notarytool store-credentials`> to notarize
#   SIGN_KEYCHAIN=<path>   look for the identity in this keychain (as well as the search list)
#   SIGN_TIMESTAMP=0       skip the secure timestamp (it needs timestamp.apple.com; it works for a
#                          self-signed certificate too, and keeps signatures valid past its expiry)
#
# dist/ gets the app, Hey-Mint-<version>-arm64.dmg, its .sha256 and latest.json (what the app's
# updater reads: version, DMG name, sha256, notes, minimum macOS).
#
# Needs on the build Mac: Xcode command line tools, python3 (3.11+), and Homebrew's
# portaudio (PyAudio is compiled against it; the library is copied into the app).
set -euo pipefail
trap 'echo "build_app.sh failed at line $LINENO: $BASH_COMMAND" >&2' ERR
cd "$(dirname "$0")/.."
ROOT="$PWD"

VERSION="${VERSION:-$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')}"
PY_RELEASE=20260924
PY_VERSION=3.12.14
PY_FILE="cpython-${PY_VERSION}+${PY_RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_RELEASE}/${PY_FILE/+/%2B}"
IDENTIFIER="io.github.shivatmax.heymint"
MIN_MACOS=14.2
# Size budget (MB of disk for the app, millions of bytes for the DMG): the build stops above it. Raise it only for
# something users need in the app itself; rarely used things belong in mint/core/extras.py.
MAX_APP_MB=200
MAX_DMG_MB=62

CACHE="$ROOT/build/cache"
DIST="$ROOT/dist"
APP="$DIST/Hey Mint.app"
RES="$APP/Contents/Resources"
mkdir -p "$CACHE" "$DIST"

[[ "$(uname -m)" == "arm64" ]] || { echo "Build on an Apple silicon Mac (the app is arm64)." >&2; exit 1; }
brew --prefix portaudio >/dev/null 2>&1 || { echo "Install portaudio first: brew install portaudio" >&2; exit 1; }

# --- a self-contained Python --------------------------------------------------------------
if [[ ! -f "$CACHE/$PY_FILE" ]]; then
  echo "Downloading Python ${PY_VERSION}…"
  curl -fsSL -o "$CACHE/$PY_FILE.part" "$PY_URL"
  curl -fsSL -o "$CACHE/SHA256SUMS-$PY_RELEASE" \
    "https://github.com/astral-sh/python-build-standalone/releases/download/${PY_RELEASE}/SHA256SUMS"
  want=$(awk -v f="$PY_FILE" '$2 == f {print $1}' "$CACHE/SHA256SUMS-$PY_RELEASE")
  have=$(shasum -a 256 "$CACHE/$PY_FILE.part" | cut -d' ' -f1)
  [[ -n "$want" && "$want" == "$have" ]] || { echo "Python download failed its checksum" >&2; exit 1; }
  mv "$CACHE/$PY_FILE.part" "$CACHE/$PY_FILE"
fi

echo "Assembling Hey Mint.app ${VERSION}…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/runtime" "$RES/app/models"
tar -xzf "$CACHE/$PY_FILE" -C "$RES/runtime"          # -> runtime/python
PYHOME="$RES/runtime/python"
PY="$PYHOME/bin/python3"
ln -sf python3 "$PYHOME/bin/python"                   # the launcher runs .venv/bin/python

echo "Installing Mint's libraries…"
# openWakeWord only for its two feature models (mint/voice/features.py): without its dependencies, which are
# scipy and scikit-learn (~105 MB) for training code the app never runs. Video downloads (yt-dlp, Deno, ffmpeg,
# ~75 MB download) aren't in requirements.txt at all: Mint fetches them the first time (mint/core/extras.py).
# anthropic (37 MB) is an add-on too. It is installed here from the add-on's own pin, so the libraries it needs are in
# the app at versions that fit it, and removed again below; the add-on is then fetched and tried for real.
mkdir -p "$ROOT/build"
grep -v -E '^[[:space:]]*(openwakeword|anthropic)' requirements.txt > "$ROOT/build/requirements-app.txt"
CLAUDE_SPEC=$(PYTHONPATH="$ROOT" python3 -B -c 'from mint.core import extras; print(extras.CLAUDE_SDK.specs[0])')
echo "$CLAUDE_SPEC" >> "$ROOT/build/requirements-app.txt"
OWW_SPEC=$(grep -E '^[[:space:]]*openwakeword' requirements.txt | sed 's/#.*//' | tr -d '[:space:]')
"$PY" -m pip install --quiet --no-cache-dir --disable-pip-version-check -r "$ROOT/build/requirements-app.txt"
"$PY" -m pip install --quiet --no-cache-dir --disable-pip-version-check --no-deps "${OWW_SPEC:-openwakeword}"

# Libraries linked from outside the app (portaudio) are copied in and relinked.
TOOLS="$ROOT/build/tools"
[[ -x "$TOOLS/bin/delocate-path" ]] || { python3 -m venv "$TOOLS" && "$TOOLS/bin/pip" install --quiet delocate; }
SITE=$("$PY" -c 'import site; print(site.getsitepackages()[0])')
"$TOOLS/bin/delocate-path" -L .dylibs "$SITE/pyaudio" >/dev/null

echo "Fetching models…"
"$PY" - <<'PY'
import hashlib, importlib.util, os, socket, urllib.request
socket.setdefaulttimeout(60)
# Only the two shared feature models Mint's own detector uses (not `import openwakeword`: installed without its
# dependencies, it can't be imported). openWakeWord's prebuilt wake word models carry a non-commercial licence
# and are not needed.
BASE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
MODELS = {"melspectrogram.onnx": "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
          "embedding_model.onnx": "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f"}
spec = importlib.util.find_spec("openwakeword")
target = os.path.join(list(spec.submodule_search_locations)[0], "resources", "models")
os.makedirs(target, exist_ok=True)
for name, sha in MODELS.items():
    path = os.path.join(target, name)
    if not os.path.exists(path):
        urllib.request.urlretrieve(BASE + name, path + ".part")
        os.replace(path + ".part", path)
    if hashlib.sha256(open(path, "rb").read()).hexdigest() != sha:
        os.remove(path)
        raise SystemExit(f"wake word model {name}: checksum mismatch")
PY
cp models/hey_mint.json models/hey_mint_data.npz "$RES/app/models/"
# Not the voice lock's model (campplus.onnx, 28 MB): Mint fetches it for people who use it. That it can still be had,
# with the checksum Mint expects, is checked here with Mint's own downloader (kept in build/cache between builds).
PYTHONPATH="$ROOT" CACHE="$CACHE" "$PY" -B - <<'PY'
import dataclasses, os
from mint.core import extras
extras.fetch(dataclasses.replace(extras.VOICE_MODEL, where=os.path.join(os.environ["CACHE"], "campplus.onnx")))
kept = os.path.join(os.environ["CACHE"], "campplus.onnx")
if extras._sha256(__import__("pathlib").Path(kept)) != extras.VOICE_MODEL.sha256:
    os.remove(kept)
    raise SystemExit("the cached voice lock model has the wrong checksum (removed: build again)")
PY

# What must never come back into the app by way of a dependency (with them the app was 632 MB).
for heavy in scipy sklearn yt_dlp imageio_ffmpeg Cryptodome curl_cffi; do
  [[ ! -e "$SITE/$heavy" ]] || { echo "$heavy is in the app again (a new dependency brought it?): ~100 MB" >&2; exit 1; }
done
[[ ! -e "$PYHOME/bin/deno" ]] || { echo "Deno (80 MB) is in the app again: it belongs to the video add-on" >&2; exit 1; }

# Slim the runtime: tests, headers, pip and the parts of the standard library Mint never uses.
rm -rf "$PYHOME/include" "$PYHOME/share" "$PYHOME/lib/pkgconfig"
# The python3.12 binary has the interpreter built in; the shared library (17 MB) is only for embedding it.
rm -f "$PYHOME/lib/libpython3.12.dylib" "$PYHOME/bin/python3.12-config" "$PYHOME/bin/python3-config"
STD="$PYHOME/lib/python3.12"
# ensurepip stays for its pip wheel (2 MB): mint/core/extras.py installs add-ons with it (pip itself is removed).
rm -rf "$STD/test" "$STD/idlelib" "$STD/tkinter" "$STD/turtledemo" "$STD/lib2to3" "$STD/pydoc_data"
ls "$STD"/ensurepip/_bundled/pip-*.whl >/dev/null || { echo "Python came without ensurepip's pip wheel" >&2; exit 1; }
find "$SITE" -type d \( -name tests -o -name test \) -prune -exec rm -rf {} +
rm -rf "$SITE/PyObjCTest" "$PYHOME"/lib/libtcl* "$PYHOME"/lib/libtk* "$PYHOME"/lib/tcl* "$PYHOME"/lib/tk* "$PYHOME"/lib/itcl* "$PYHOME"/lib/thread*
# onnxruntime's model-conversion tools (not the runtime), and sources, headers and type stubs no one reads here.
rm -rf "$SITE/onnxruntime/transformers" "$SITE/onnxruntime/quantization" "$SITE/onnxruntime/tools"
find "$SITE" -type f \( -name '*.pyi' -o -name '*.pyx' -o -name '*.pxd' -o -name '*.h' -o -name '*.c' \
  -o -name '*.cpp' \) -delete
"$PY" -m pip uninstall --quiet --yes pip >/dev/null 2>&1 || true
find "$PYHOME" -name '__pycache__' -type d -prune -exec rm -rf {} +

rm -rf "$SITE/anthropic" "$SITE"/anthropic-*.dist-info       # the add-on: see CLAUDE_SPEC above

# Smaller libraries: local symbols (only a debugger reads them; about 32 MB, a third of onnxruntime) and the Intel half
# of pyobjc's universal libraries (this app is Apple silicon only). Exported symbols stay. Either change voids a
# file's signature, and arm64 won't load it unsigned: signed ad hoc here, with the real identity at the end.
echo "Stripping libraries…"
while IFS= read -r -d '' file; do
  kind=$(file -b "$file")
  [[ "$kind" == *Mach-O* ]] || continue
  if [[ "$kind" == *"universal binary"* ]]; then
    lipo "$file" -thin arm64 -output "$file.thin"
    chmod 755 "$file.thin"
    mv -f "$file.thin" "$file"
  fi
  strip -x "$file" 2>/dev/null
  codesign --force --sign - "$file" 2>/dev/null
done < <(find "$PYHOME" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0)

# Every library in requirements.txt must import with the app's own Python (a build once shipped without httpx and
# web_search failed for that user). After the slimming above, so what it removed is tested too.
# -B, not PYTHONDONTWRITEBYTECODE: -I ignores every PYTHON* variable, and the .pyc it wrote for every library
# (32 MB, never read: sitecustomize below moves the cache) was shipped inside the app.
"$PY" -I -B "$ROOT/packaging/check_runtime.py" requirements.txt \
  || { echo "the app's Python is missing libraries Mint needs (see above): not building the DMG" >&2; exit 1; }
# The standard library is compiled here; the libraries (~95 MB of .pyc) are compiled on first use instead, into
# ~/Library/Caches/Hey Mint/pycache (sitecustomize.py below) - never inside the app, whose signature covers it.
# unchecked-hash: Python never compares them with the sources, so it never tries to rewrite one inside the app.
"$PY" -E -m compileall -q -j 0 --invalidation-mode unchecked-hash -x 'site-packages' "$STD" >/dev/null || true
cat > "$SITE/sitecustomize.py" <<'PY'
# Hey Mint: this Python is inside the signed app and ships no .pyc files for its libraries (95 MB smaller).
# Python compiles them on first use and keeps them in the user's cache folder, never inside the app.
import os
import sys

if not sys.pycache_prefix:
    sys.pycache_prefix = os.path.join(os.path.expanduser("~"), "Library", "Caches", "Hey Mint", "pycache")
PY
# sitecustomize itself (and the other top-level modules) is imported before it can set that: compiled here,
# or Python would write its .pyc into the app on first start and break the app's signature. -S: without running it.
"$PY" -E -S -m compileall -q -l --invalidation-mode unchecked-hash "$SITE" >/dev/null

# --- Mint's code ----------------------------------------------------------------------------
rsync -a --exclude '__pycache__' mint "$RES/app/"
# Not media/tour: the launcher never copies it out of the app, so the welcome tour has always played its clips
# from the guide site (mint/ui/onboarding.py _media); the 7.5 MB in the app went unused.
cp custom.example.json .env.example "$RES/app/"
echo "$VERSION-$(git rev-parse --short HEAD 2>/dev/null || date +%s)" > "$RES/app/BUILD_ID"

# --- the launcher, icon and Info.plist ------------------------------------------------------
xcrun swiftc -O -target "arm64-apple-macos$MIN_MACOS" launcher/ear/*.swift -o "$APP/Contents/MacOS/Mint"
# The screen-control engine behind the `desktop` tool (launcher/engine), started by Mint on demand.
echo "Building the screen-control engine…"
(cd launcher/engine && xcrun swift build -c release >/dev/null)
cp "$(cd launcher/engine && xcrun swift build -c release --show-bin-path)/JevDesktop" "$APP/Contents/MacOS/MintEngine"
# Meeting notes: the call's audio and the mic as two tracks (launcher/recorder).
echo "Building the meeting recorder…"
xcrun swiftc -O -target "arm64-apple-macos$MIN_MACOS" launcher/recorder/*.swift launcher/ear/PlainMic.swift -o "$APP/Contents/MacOS/MintRecorder" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker launcher/recorder/Info.plist
# Screen recordings: ScreenCaptureKit into an .mp4 (launcher/screenrec).
echo "Building the screen recorder…"
xcrun swiftc -O -target "arm64-apple-macos$MIN_MACOS" launcher/screenrec/*.swift -o "$APP/Contents/MacOS/MintScreen" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker launcher/screenrec/Info.plist
# The program in the icons of Mint apps in Applications (launcher/opener; mint/tools/mac_apps.py copies it).
xcrun swiftc -O -target "arm64-apple-macos$MIN_MACOS" launcher/opener/main.swift -o "$APP/Contents/MacOS/MintOpener"
PYTHONPYCACHEPREFIX="$ROOT/build/pycache" "$PY" launcher/make_icon.py "$RES/Mint.icns" >/dev/null
BUILD_NUMBER="${BUILD_NUMBER:-$(git rev-list --count HEAD 2>/dev/null || echo 1)}"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key>          <string>$IDENTIFIER</string>
  <key>CFBundleName</key>                <string>Hey Mint</string>
  <key>CFBundleDisplayName</key>         <string>Hey Mint</string>
  <key>CFBundleExecutable</key>          <string>Mint</string>
  <key>CFBundleIconFile</key>            <string>Mint</string>
  <key>CFBundlePackageType</key>         <string>APPL</string>
  <key>CFBundleShortVersionString</key>  <string>$VERSION</string>
  <key>CFBundleVersion</key>             <string>$BUILD_NUMBER</string>
  <key>LSMinimumSystemVersion</key>      <string>$MIN_MACOS</string>
  <key>LSArchitecturePriority</key>      <array><string>arm64</string></array>
  <key>LSUIElement</key>                 <true/>
  <key>NSHighResolutionCapable</key>     <true/>
  <key>NSHumanReadableCopyright</key>    <string>Hey Mint contributors, GPL-3.0</string>
  <key>MintArguments</key>               <array><string>--hands-free</string></array>

  <key>NSMicrophoneUsageDescription</key>
  <string>Mint listens for its wake word on this Mac, and streams your voice to Gemini only after you say it.</string>
  <key>NSAudioCaptureUsageDescription</key>
  <string>Mint records a call's audio only when you click Record meeting. With Mint Sound it changes the volume of the apps you choose; that is not recorded.</string>
  <key>NSAppleEventsUsageDescription</key>
  <string>Mint controls apps such as Notes, Mail and System Events when you ask it to.</string>
  <key>NSCalendarsFullAccessUsageDescription</key>
  <string>Mint reads your calendar when you ask what is on your schedule.</string>
  <key>NSCalendarsUsageDescription</key>
  <string>Mint reads your calendar when you ask what is on your schedule.</string>
  <key>NSRemindersFullAccessUsageDescription</key>
  <string>Mint creates reminders when you ask it to.</string>
  <key>NSRemindersUsageDescription</key>
  <string>Mint creates reminders when you ask it to.</string>
  <key>NSDesktopFolderUsageDescription</key>
  <string>Mint finds and opens the files and folders you ask for.</string>
  <key>NSDocumentsFolderUsageDescription</key>
  <string>Mint finds and opens the files and folders you ask for.</string>
  <key>NSDownloadsFolderUsageDescription</key>
  <string>Mint finds and opens the files and folders you ask for.</string>
</dict>
</plist>
PLIST

# --- what must stay out, and the add-on that replaces it ------------------------------------
[[ ! -e "$RES/app/models/campplus.onnx" && ! -e "$SITE/anthropic" ]] \
  || { echo "campplus.onnx or anthropic is in the app again (they are add-ons: mint/core/extras.py)" >&2; exit 1; }
# The Claude add-on as a user gets it: fetched with this app's Python (its bundled pip), then imported.
rm -rf "$ROOT/build/addon-check"
PYTHONPATH="$RES/app" PYTHONDONTWRITEBYTECODE=1 MINT_EXTRAS_DIR="$ROOT/build/addon-check" \
  "$PY" -B -c 'from mint.core import extras; extras.ensure(extras.CLAUDE_SDK); import anthropic; anthropic.Anthropic(api_key="check")' \
  || { echo "the Claude add-on doesn't install or import with the app's Python" >&2; exit 1; }
rm -rf "$ROOT/build/addon-check"
find "$RES/app" -name '__pycache__' -type d -prune -exec rm -rf {} +
# .pyc only where Python reads them from inside the app: the standard library's own folders and the few modules
# imported before sitecustomize.
stray=$(find "$SITE" -mindepth 2 -name '*.pyc' ! -path "$SITE/__pycache__/*" | head -3)
[[ -z "$stray" ]] || { echo "compiled files in the libraries again (32 MB of them once): $stray" >&2; exit 1; }
app_mb=$(( $(du -sk "$APP" | cut -f1) / 1024 ))
echo "App: ${app_mb} MB (budget ${MAX_APP_MB})"
(( app_mb <= MAX_APP_MB )) || { echo "the app is over its size budget: what got bigger? (du -sh \"$PYHOME\"/lib/python3.12/site-packages/*)" >&2; exit 1; }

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
if [[ ! -x "$TOOLS/bin/dmgbuild" ]]; then "$TOOLS/bin/pip" install --quiet dmgbuild >/dev/null 2>&1 || true; fi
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
