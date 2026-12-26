#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Mint Video with HandBrake's real engine, from the button that fetches it to the finished videos. No window is shown, nothing is heard
# and nothing outside a temporary folder is touched. It needs ffmpeg (brew install ffmpeg) to make its test videos.
#
#   tests/video_app.sh            the whole app once                          about a minute
#   tests/video_app.sh kinds      every kind of picture, sound and file       about a minute
#   tests/video_app.sh presets    every preset of HandBrake's                 about a minute
#
# ENGINE=path/to/HandBrakeCLI-1.12.0.dmg uses a file that is here already. PICTURES=folder keeps pictures of the window.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v ffmpeg >/dev/null || { echo "ffmpeg is needed: brew install ffmpeg"; exit 1; }
room="$(mktemp -d "${TMPDIR:-/tmp}/convert-videos.XXXXXX")"
trap 'rm -rf "$room"' EXIT
make() { ffmpeg -nostdin -loglevel error -y "$@"; }

python="${PYTHON:-.venv/bin/python}"
"$python" scripts/mint_apps.py test video >/dev/null
export VIDEO_CHECK_ENGINE="${ENGINE:-fetch}" VIDEO_CHECK_VIDEOS="$room" VIDEO_CHECK_PICTURES="${PICTURES:-}" VIDEO_CHECK_EVERY="${1:-}"
if [ -n "${1:-}" ]; then
  make -f lavfi -i testsrc=s=320x240:r=25 -f lavfi -i sine=440 -t 1 -c:v mpeg4 -q:v 3 -c:a ac3 -ac 2 "$room/clip.mkv"
else
  [ -z "${PICTURES:-}" ] || mkdir -p "$PICTURES"
  printf '1\n00:00:01,000 --> 00:00:04,000\nHello there\n' > "$room/s.srt"
  printf ';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=10\ntitle=Start\n[CHAPTER]\nTIMEBASE=1/1\nSTART=10\nEND=20\ntitle=Second part\n' > "$room/m.txt"
  make -f lavfi -i testsrc2=s=1920x1080:r=30 -f lavfi -i sine=440 -f lavfi -i sine=660 -i "$room/s.srt" -i "$room/m.txt" -map 0 -map 1 -map 2 -map 3 -map_metadata 4 -t 20 \
    -c:v libx264 -preset ultrafast -crf 18 -c:a ac3 -c:s srt -metadata:s:a:0 language=eng -metadata:s:a:1 language=hin -metadata:s:s:0 language=eng "$room/Holiday film.mkv" &
  make -f lavfi -i testsrc2=s=1080x1920:r=60 -f lavfi -i sine=440 -t 5 -c:v libx264 -preset ultrafast -crf 18 -pix_fmt yuv420p -c:a aac "$room/phone.mp4" &
  make -f lavfi -i testsrc2=s=640x480:r=25 -t 6 -vf pad=640:600:0:60 -c:v mpeg4 -q:v 3 "$room/bars.avi" &
  make -f lavfi -i testsrc2=s=1280x720:r=30 -t 4 -c:v libx265 -preset ultrafast -pix_fmt yuv420p10le -tag:v hvc1 \
    -x265-params log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc -color_primaries bt2020 -color_trc arib-std-b67 -colorspace bt2020nc "$room/hdr.mov" &
  make -f lavfi -i smptebars=s=720x576:r=50 -f lavfi -i sine=440 -t 4 -vf "tinterlace=4,setsar=64/45" -flags +ilme+ildct -c:v mpeg2video -b:v 4M -c:a mp2 "$room/tv.mpg" &
  wait
  echo "not a video" > "$room/bad.mp4"
fi
if [ -z "${1:-}" ]; then ./build/mint-apps/MintVideoTests; exit; fi
# The engine mostly waits for itself on videos this small, so the parts go side by side.
if [ "$VIDEO_CHECK_ENGINE" = fetch ]; then
  curl -fsSL -o "$room/engine.dmg" "$(sed -n 's/.*static let from = URL(string: "\(.*\)")!/\1/p' mint-apps/video/Sources/Engine.swift)"
  VIDEO_CHECK_ENGINE="$room/engine.dmg"
fi
runs=()
for part in 0 1 2 3; do
  cp -c "$VIDEO_CHECK_ENGINE" "$room/engine-$part.dmg" 2>/dev/null || cp "$VIDEO_CHECK_ENGINE" "$room/engine-$part.dmg"       # (one image can't be opened twice at a time)
  VIDEO_CHECK_ENGINE="$room/engine-$part.dmg" VIDEO_CHECK_EVERY="$1 $part 4" ./build/mint-apps/MintVideoTests & runs+=($!)
done
well=0
for run in "${runs[@]}"; do wait "$run" || well=1; done
exit $well
