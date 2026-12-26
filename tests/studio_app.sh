#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
#
# Mint Studio on real videos: everything it can save, the editor, the windows and the voice. No window is shown, nothing is heard or
# recorded, and nothing outside a temporary folder is touched (one test project goes to the Trash). It needs ffmpeg (brew install
# ffmpeg) to make its test videos. About half a minute.
#
#   tests/studio_app.sh [saves|editor|looks|cut|long|voice|booth ...]        PICTURES=folder keeps pictures of the windows
#   tests/studio_app.sh record       the recorder too: it films one window of its own that lies under the desktop. macOS must allow it
set -euo pipefail
cd "$(dirname "$0")/.."
command -v ffmpeg >/dev/null || { echo "ffmpeg is needed: brew install ffmpeg"; exit 1; }
room="$(mktemp -d "${TMPDIR:-/tmp}/mint-studio.XXXXXX")"
trap 'rm -rf "$room"' EXIT
films="$room/films"; mkdir "$films"
make() { ffmpeg -nostdin -loglevel error -y "$@"; }
[ -z "${PICTURES:-}" ] || mkdir -p "$PICTURES"

# (READY=1: the program is built already)
if [ -n "${READY:-}" ]; then true; else "${PYTHON:-.venv/bin/python}" scripts/mint_apps.py test studio >/dev/null; fi &
build=$!
say -v Samantha -o "$room/a.aiff" "Here is how you add a filter to the list." 
say -v Samantha -o "$room/b.aiff" "Now click the green button and you are done."
make -i "$room/a.aiff" -i "$room/b.aiff" -f lavfi -t 2.5 -i anoisesrc=a=0.0008:r=22050 -filter_complex "[0]aresample=48000[a];[1]aresample=48000[b];[2]aresample=48000[q];[a][q][b]concat=n=3:v=0:a=1" "$films/voice.wav" &
make -f lavfi -i testsrc2=s=1280x720:r=60:d=12 -c:v libx264 -preset ultrafast -pix_fmt yuv420p "$films/screen.mp4" &
make -f lavfi -i smptebars=s=640x480:r=30:d=12 -c:v libx264 -preset ultrafast -pix_fmt yuv420p "$films/camera.mp4" &
make -f lavfi -i color=red:s=1280x720:r=30:d=2 -f lavfi -i color=green:s=1280x720:r=30:d=2 -f lavfi -i color=blue:s=1280x720:r=30:d=2 -f lavfi -i sine=440:d=6 \
  -filter_complex "[0][1][2]concat=n=3,scale=out_color_matrix=bt709,format=yuv420p" -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:v libx264 -preset ultrafast -c:a aac "$films/colors.mp4" &
make -f lavfi -i testsrc2=s=960x540:r=30:d=2 -f lavfi -i sine=300:d=2 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac "$room/flat.mp4" && make -display_rotation 90 -i "$room/flat.mp4" -c copy "$films/phone.mov" &
make -f lavfi -i testsrc2=s=640x360:r=25:d=3 -c:v libx264 -preset ultrafast -pix_fmt yuv420p "$films/silent.mp4" &
make -f lavfi -i testsrc2=s=900x600 -frames:v 1 "$films/photo.png" &
make -f lavfi -i sine=500:d=2 "$films/tone.wav" &
make -f lavfi -i "sine=700:d=0.5" -af "adelay=2000,apad=pad_dur=1.5" "$films/beep.wav" &
make -f lavfi -i color=gray:s=320x180:r=15:d=2 -f lavfi -i anullsrc=r=48000:d=2 -f lavfi -i "sine=700:d=1,adelay=1000" -map 0 -map 1 -map 2 -t 2 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac -disposition:a:0 default -disposition:a:1 default "$films/tracks.mov" &
bird="/Library/User Pictures/Animals/Parrot.heic"
sips -s format png "$bird" --out "$films/bird.png" >/dev/null && make -loop 1 -i "$films/bird.png" -t 2 -vf "scale=700:-2,crop=640:480:'30+15*sin(t*3)':'(ih-oh)/2',format=yuv420p" -r 15 -c:v libx264 -preset ultrafast "$films/bird.mp4" &
make -f lavfi -i color=0x00b140:s=640x360:r=15:d=1 -vf "drawbox=x=220:y=80:w=200:h=200:color=0xf0a020:t=fill,scale=out_color_matrix=bt709,format=yuv420p" -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:v libx264 -preset ultrafast "$films/green.mp4" &
case " $* " in *" long "*|"  ") make -f lavfi -i testsrc2=s=1920x1080:r=60:d=30 -f lavfi -i sine=300:d=30 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac "$room/part.mp4" \
  && make -stream_loop 3 -i "$room/part.mp4" -c copy "$films/long.mp4" & ;; esac
echo "not a video" > "$films/broken.mp4"; echo "text" > "$films/notes.txt"
wait $build
wait

well=0; runs=()
[ $# -gt 0 ] || set -- saves editor looks cut long voice booth
for part in "$@"; do
  mkdir "$room/$part"
  (STUDIO_CHECK_FILMS="$films" STUDIO_CHECK_PART="$part" STUDIO_CHECK_PICTURES="${PICTURES:-}" MINT_STUDIO_HOME="$room/$part" MINT_STUDIO_SILENT=1 MINT_STUDIO_PLAIN=1 \
    ./build/mint-apps/MintStudioTests 2>"$room/$part.err" | sed "s/^/$part: /" | tee "$room/$part.out"; grep -q " checks, 0 wrong$" "$room/$part.out") & runs+=($!)
done
for run in "${runs[@]}"; do wait "$run" || well=1; done
[ $well = 0 ] || tail -n 5 "$room"/*.err
exit $well
