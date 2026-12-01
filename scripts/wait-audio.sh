#!/usr/bin/env bash
# ExecStartPre: wait (max 30 s) for the user's PipeWire-Pulse socket so the first
# output detection doesn't fail at boot. Never blocks the service from starting.
SOCK="${PULSE_SERVER#unix:}"
SOCK="${SOCK:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/pulse/native}"
for _ in $(seq 30); do
  [ -S "$SOCK" ] && command -v pactl >/dev/null && pactl info >/dev/null 2>&1 && exit 0
  sleep 1
done
echo "wait-audio: PipeWire not ready after 30 s ($SOCK) - starting anyway" >&2
exit 0
