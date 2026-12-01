#!/usr/bin/env bash
# Copy the pi-Mp3 starter library (royalty-free music + announcement chimes) into the media folder.
# usage: seed-library.sh <pi-mp3.zip | pi-mp3 folder | https://...zip> [media_dir] [owner]
# Existing files are never overwritten.
set -euo pipefail
SRC=${1:?zip, folder or URL}; DEST=${2:-/home/pi/media}; OWNER=${3:-}
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
case "$SRC" in
  http://*|https://*) echo "[seed] downloading $SRC"; curl -fL --retry 3 -o "$TMP/seed.zip" "$SRC"; SRC="$TMP/seed.zip" ;;
esac
if [ -f "$SRC" ]; then
  command -v unzip >/dev/null || { echo "[seed] unzip missing (apt install unzip)"; exit 1; }
  unzip -q "$SRC" -d "$TMP/x"
  SRC=$(find "$TMP/x" -mindepth 1 -maxdepth 1 -type d | head -1)
  [ -n "$SRC" ] || SRC="$TMP/x"
fi
[ -d "$SRC" ] || { echo "[seed] not found: $SRC"; exit 1; }
mkdir -p "$DEST"
cp -rn "$SRC"/. "$DEST"/
[ -n "$OWNER" ] && chown -R "$OWNER:$OWNER" "$DEST"
echo "[seed] library copied to $DEST ($(find "$DEST" -type f \( -iname '*.mp3' -o -iname '*.wav' -o -iname '*.ogg' -o -iname '*.flac' -o -iname '*.m4a' \) | wc -l) audio files)"
