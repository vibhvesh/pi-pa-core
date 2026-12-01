#!/usr/bin/env bash
# Pi PA core - one-line installer / updater for Raspberry Pi OS Bookworm.
#
#   curl -fsSL https://raw.githubusercontent.com/vibhvesh/pi-pa-core/main/get.sh | sudo bash
#
# With settings (env vars go AFTER sudo):
#   curl -fsSL https://raw.githubusercontent.com/vibhvesh/pi-pa-core/main/get.sh | \
#     sudo PA_SSID="School-PA" PA_WIFI_PASS="secret123" ADMIN_PIN=1234 PA_SEED_LIBRARY=1 bash
#
# Re-run the same line to update (settings from the first install are kept).
#   PA_SEED_LIBRARY=1     also download the pi-Mp3 starter library (~170 MB royalty-free music + chimes)
#   PA_SEED_URL=...       custom zip for the starter library
#   PA_BRANCH=main        branch/tag to install;  PA_REPO=owner/name  fork to install from
#   INSTALL_DIR=/opt/pi-pa-core
# Everything else (PA_SSID, PA_WIFI_PASS, PA_COUNTRY, ADMIN_PIN, PTT_PIN, DEFAULT_OUTPUT,
# DUCK_MODE, MEDIA_DIR, PA_USER, ...) is passed to install.sh - see README.
set -euo pipefail

main() {
  local repo="${PA_REPO:-vibhvesh/pi-pa-core}" branch="${PA_BRANCH:-main}"
  local dir="${INSTALL_DIR:-/opt/pi-pa-core}"
  local seed_url="${PA_SEED_URL:-https://github.com/${repo}/releases/download/seed-v1/pi-mp3.zip}"
  say() { printf '\033[1;36m[get]\033[0m %s\n' "$*"; }

  [ "$(id -u)" -eq 0 ] || { echo "Please run with sudo:  curl -fsSL <url>/get.sh | sudo bash"; exit 1; }
  if ! command -v git >/dev/null; then
    say "installing git"
    apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git ca-certificates curl >/dev/null
  fi

  if [ -d "$dir/.git" ]; then
    say "updating $dir ($repo@$branch)"
    git -C "$dir" remote set-url origin "https://github.com/$repo.git"
    git -C "$dir" fetch -q --depth 1 origin "$branch"
    git -C "$dir" reset -q --hard FETCH_HEAD
  elif [ -d "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
    say "converting existing $dir to a git checkout"
    git -C "$dir" init -q
    git -C "$dir" remote add origin "https://github.com/$repo.git" 2>/dev/null || git -C "$dir" remote set-url origin "https://github.com/$repo.git"
    git -C "$dir" fetch -q --depth 1 origin "$branch"
    git -C "$dir" reset -q --hard FETCH_HEAD
  else
    say "downloading $repo@$branch to $dir"
    git clone -q --depth 1 --branch "$branch" "https://github.com/$repo.git" "$dir"
  fi
  say "version: $(git -C "$dir" log -1 --format='%h %s')"

  if [ "${PA_SEED_LIBRARY:-0}" = 1 ] && [ -z "${SEED_LIBRARY:-}" ]; then
    export SEED_LIBRARY="$seed_url"
  fi
  export INSTALL_DIR="$dir"
  # stdin is the piped script itself - give install.sh a clean stdin
  bash "$dir/install.sh" </dev/null
}

main "$@"
