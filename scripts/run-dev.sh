#!/usr/bin/env bash
# Run the backend on a laptop/box with mock audio + fake pactl/bluetoothctl (no Pi needed).
#   ./scripts/run-dev.sh                              -> http://localhost:8080
#   PA_MEDIA_DIRS=~/Music ./scripts/run-dev.sh        (index your own music)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEV="${DEV_DIR:-/tmp/pi-pa-core-dev}"
mkdir -p "$DEV"/{media,data,run}
export PA_MOCK_AUDIO="${PA_MOCK_AUDIO:-1}" PA_HTTP_PORT="${PA_HTTP_PORT:-8080}" PA_HTTPS_PORT="${PA_HTTPS_PORT:-8443}"
export PA_MEDIA_DIRS="${PA_MEDIA_DIRS:-$DEV/media}" PA_MOUNT_BASE="${PA_MOUNT_BASE:-$DEV/mnt}"
export PA_DATA_DIR="$DEV/data" PA_RUN_DIR="$DEV/run" PA_WEB_DIR="$ROOT/web"
export PA_TLS_CERT="$DEV/pa.crt" PA_TLS_KEY="$DEV/pa.key"
if [ ! -f "$PA_TLS_CERT" ] && command -v openssl >/dev/null; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=pa.local" \
    -addext "subjectAltName=DNS:pa.local,DNS:localhost,IP:127.0.0.1" -keyout "$PA_TLS_KEY" -out "$PA_TLS_CERT" 2>/dev/null
fi
cd "$ROOT/backend"
exec "${PYTHON:-python3}" -m pacore.server
