#!/usr/bin/env bash
# =====================================================================================
#  Pi PA core installer - Raspberry Pi OS Bookworm 64-bit (Lite or Desktop), Pi 3B+/4/5
#  One line (fresh Pi with internet over Ethernet or Wi-Fi):
#     curl -fsSL https://raw.githubusercontent.com/vibhvesh/pi-pa-core/main/get.sh | sudo bash
#  Or from a checkout:   sudo ./install.sh
#  Settings via env, e.g.  sudo PA_SSID="School-PA" PA_WIFI_PASS="secret123" ./install.sh
#  Re-running updates the app and keeps your previous settings (saved in
#  /etc/pi-pa-core/install.conf); env vars you pass win.
# =====================================================================================
set -euo pipefail

VARS="PA_SSID PA_WIFI_PASS PA_COUNTRY PA_AP_IFACE PA_AP_BAND PA_AP_CHANNEL PA_AP_ADDR PA_HOSTNAME PA_USER MEDIA_DIR ADMIN_PIN PTT_PIN DEFAULT_OUTPUT DUCK_MODE MUSIC_VOLUME INSTALL_DIR"
CONF=/etc/pi-pa-core/install.conf

# ---- previous settings are defaults (env wins)
load_saved() {
  local line k v
  [ -f "$CONF" ] || return 0
  while IFS= read -r line; do
    k=${line%%=*}; v=${line#*=}
    case " $VARS " in *" $k "*) [ -n "${!k+x}" ] || printf -v "$k" '%s' "$v" ;; esac
  done < "$CONF"
}
load_saved

# ----------------------------- SETTINGS --------------------------------------------
PA_SSID="${PA_SSID:-PA-System}"              # hotspot name phones join
PA_WIFI_PASS="${PA_WIFI_PASS:-pa-system-123}" # >= 8 chars
PA_COUNTRY="${PA_COUNTRY:-IN}"               # Wi-Fi regulatory country
PA_AP_IFACE="${PA_AP_IFACE:-wlan0}"          # radio for the hotspot
PA_AP_BAND="${PA_AP_BAND:-bg}"               # bg = 2.4 GHz (best range/compat), a = 5 GHz
PA_AP_CHANNEL="${PA_AP_CHANNEL:-6}"
PA_AP_ADDR="${PA_AP_ADDR:-10.42.0.1/24}"
PA_HOSTNAME="${PA_HOSTNAME:-pa}"             # -> http://pa.local
PA_USER="${PA_USER:-${SUDO_USER:-}}"         # login user that owns the audio session
if [ -z "$PA_USER" ] || [ "$PA_USER" = root ]; then PA_USER=$(getent passwd 1000 | cut -d: -f1); fi
MEDIA_DIR="${MEDIA_DIR:-/home/$PA_USER/media}"
ADMIN_PIN="${ADMIN_PIN:-}"                   # PIN for output/schedule/transport (empty = open)
PTT_PIN="${PTT_PIN:-}"                       # PIN to talk (empty = anyone on the Wi-Fi)
DEFAULT_OUTPUT="${DEFAULT_OUTPUT:-auto}"     # auto | usb | bluetooth | jack | hdmi
DUCK_MODE="${DUCK_MODE:-pause}"              # pause | duck  (what music does while someone talks)
MUSIC_VOLUME="${MUSIC_VOLUME:-80}"
INSTALL_DIR="${INSTALL_DIR:-/opt/pi-pa-core}"
SEED_LIBRARY="${SEED_LIBRARY:-}"             # path/URL to pi-mp3.zip or folder (optional starter music)
FORCE_HOTSPOT="${FORCE_HOTSPOT:-0}"          # 1 = recreate the hotspot even if unchanged
# ------------------------------------------------------------------------------------

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
log()  { printf '\033[1;32m[pa]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[pa] WARNING:\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[pa] ERROR:\033[0m %s\n' "$*"; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run with sudo"
[ ${#PA_WIFI_PASS} -ge 8 ] || die "PA_WIFI_PASS must be at least 8 characters"
id "$PA_USER" >/dev/null 2>&1 || die "user '$PA_USER' not found (set PA_USER=...)"
PA_UID=$(id -u "$PA_USER")
# shellcheck disable=SC1091
. /etc/os-release
case "${VERSION_CODENAME:-}" in bookworm|trixie) ;; *) warn "tested on Bookworm; you have ${PRETTY_NAME:-unknown}" ;; esac
MODEL=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo "unknown")
log "Model: $MODEL | user: $PA_USER (uid $PA_UID) | install dir: $INSTALL_DIR"

# ---------- 1. packages (needs internet - done before the hotspot takes over wlan0)
log "Installing packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip mpv ffmpeg pipewire pipewire-pulse wireplumber \
  libspa-0.2-bluetooth pulseaudio-utils bluez alsa-utils openssl avahi-daemon network-manager \
  iw rfkill curl unzip >/dev/null
systemctl is-active -q NetworkManager || die "NetworkManager is not active (Bookworm default; raspi-config > Advanced > Network Config)"

# ---------- 2. app files + python venv
mkdir -p "$INSTALL_DIR"
if [ "$SRC" != "$(cd "$INSTALL_DIR" && pwd)" ]; then
  log "Copying app to $INSTALL_DIR"
  for d in backend web network config systemd scripts tools; do
    rm -rf "${INSTALL_DIR:?}/$d"; cp -r "$SRC/$d" "$INSTALL_DIR/"
  done
  cp "$SRC/install.sh" "$SRC/uninstall.sh" "$INSTALL_DIR/"
fi
chmod +x "$INSTALL_DIR"/scripts/*.sh "$INSTALL_DIR"/network/*.sh
[ -x "$INSTALL_DIR/venv/bin/python" ] || python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install -q --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install -q -r "$INSTALL_DIR/backend/requirements.txt"

# ---------- 3. folders, optional starter library
mkdir -p /etc/pi-pa-core/tls /var/lib/pi-pa-core "$MEDIA_DIR"
[ -f "$MEDIA_DIR/README.txt" ] || cat > "$MEDIA_DIR/README.txt" <<TXT
Copy music here (mp3/wav/ogg/flac/m4a). Sub-folders show up as folders in the web app.
Put .m3u playlists in any folder (relative paths). USB sticks mounted under /media are indexed too.
TXT
if [ -n "$SEED_LIBRARY" ]; then
  log "Adding starter library from $SEED_LIBRARY"
  "$INSTALL_DIR/scripts/seed-library.sh" "$SEED_LIBRARY" "$MEDIA_DIR" "$PA_USER" || warn "starter library copy failed"
fi
chown -R "$PA_USER:$PA_USER" "$MEDIA_DIR" /var/lib/pi-pa-core

# ---------- 4. audio: PipeWire user session for $PA_USER, Bluetooth headless, analog jack
usermod -aG audio,bluetooth "$PA_USER"
loginctl enable-linger "$PA_USER"
systemctl --global enable pipewire.socket pipewire-pulse.socket wireplumber.service >/dev/null 2>&1 || true
mkdir -p /etc/wireplumber/bluetooth.lua.d /etc/wireplumber/wireplumber.conf.d
install -m 644 "$INSTALL_DIR/config/wireplumber/80-pa-headless.lua" /etc/wireplumber/bluetooth.lua.d/
install -m 644 "$INSTALL_DIR/config/wireplumber/80-pa-headless.conf" /etc/wireplumber/wireplumber.conf.d/
systemctl start "user@$PA_UID.service" || true
systemctl --user -M "$PA_USER@" restart pipewire pipewire-pulse wireplumber >/dev/null 2>&1 || true
systemctl enable -q --now bluetooth || warn "bluetooth service not available"
rfkill unblock bluetooth || true
if echo "$MODEL" | grep -q "Raspberry Pi 5"; then
  warn "Pi 5 has NO 3.5 mm jack: use a USB sound card, a Bluetooth speaker or HDMI."
else
  CFG=/boot/firmware/config.txt; [ -f "$CFG" ] || CFG=/boot/config.txt
  if [ -f "$CFG" ] && ! grep -q '^dtparam=audio=on' "$CFG"; then
    echo 'dtparam=audio=on' >> "$CFG"; warn "enabled the 3.5 mm jack in $CFG - reboot needed"
  fi
fi

# ---------- 5. TLS cert (browsers only allow the microphone on https)
AP_IP="${PA_AP_ADDR%/*}"
if [ ! -f /etc/pi-pa-core/tls/pa.crt ]; then
  log "Generating self-signed TLS certificate"
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$PA_HOSTNAME.local" \
    -addext "subjectAltName=DNS:$PA_HOSTNAME.local,DNS:$PA_HOSTNAME,IP:$AP_IP" \
    -keyout /etc/pi-pa-core/tls/pa.key -out /etc/pi-pa-core/tls/pa.crt 2>/dev/null
fi
chown "root:$PA_USER" /etc/pi-pa-core/tls/pa.key; chmod 640 /etc/pi-pa-core/tls/pa.key

# ---------- 6. config file + saved settings
log "Writing /etc/pi-pa-core/pa.env"
sed -e "s#^PA_MEDIA_DIRS=.*#PA_MEDIA_DIRS=$MEDIA_DIR#" \
    -e "s#^PA_WEB_DIR=.*#PA_WEB_DIR=$INSTALL_DIR/web#" \
    -e "s#^PA_DEFAULT_OUTPUT=.*#PA_DEFAULT_OUTPUT=$DEFAULT_OUTPUT#" \
    -e "s#^PA_DUCK_MODE=.*#PA_DUCK_MODE=$DUCK_MODE#" \
    -e "s#^PA_MUSIC_VOLUME=.*#PA_MUSIC_VOLUME=$MUSIC_VOLUME#" \
    -e "s#^PA_ADMIN_PIN=.*#PA_ADMIN_PIN=$ADMIN_PIN#" \
    -e "s#^PA_PTT_PIN=.*#PA_PTT_PIN=$PTT_PIN#" \
    -e "s#^PA_PORTAL_IP=.*#PA_PORTAL_IP=$AP_IP#" \
    "$INSTALL_DIR/config/pa.env.example" > /etc/pi-pa-core/pa.env
chown "root:$PA_USER" /etc/pi-pa-core/pa.env; chmod 640 /etc/pi-pa-core/pa.env
: > "$CONF"; chmod 600 "$CONF"
for k in $VARS; do printf '%s=%s\n' "$k" "${!k}" >> "$CONF"; done

# ---------- 7. service
sed -e "s#@USER@#$PA_USER#g" -e "s#@UID@#$PA_UID#g" -e "s#@DIR@#$INSTALL_DIR#g" \
  "$INSTALL_DIR/systemd/pi-pa-core.service" > /etc/systemd/system/pi-pa-core.service
install -m 755 "$INSTALL_DIR/scripts/pa-status.sh" /usr/local/bin/pa-status
systemctl daemon-reload
systemctl enable -q pi-pa-core avahi-daemon
systemctl restart pi-pa-core

# ---------- 8. hostname, Wi-Fi country, hotspot (last: may drop SSH over Wi-Fi)
if [ "$(hostname)" != "$PA_HOSTNAME" ]; then
  log "Hostname -> $PA_HOSTNAME"
  hostnamectl set-hostname "$PA_HOSTNAME"
  sed -i "s/127.0.1.1.*/127.0.1.1\t$PA_HOSTNAME/" /etc/hosts
fi
if command -v raspi-config >/dev/null; then raspi-config nonint do_wifi_country "$PA_COUNTRY" || true; else iw reg set "$PA_COUNTRY" || true; fi
rfkill unblock wifi || true
mkdir -p /etc/NetworkManager/dnsmasq-shared.d
sed "s/10\.42\.0\.1/$AP_IP/g" "$INSTALL_DIR/network/dnsmasq-pa.conf" > /etc/NetworkManager/dnsmasq-shared.d/pa-core.conf
ip link show "$PA_AP_IFACE" >/dev/null 2>&1 || die "hotspot interface $PA_AP_IFACE not found (see: iw dev)"
CUR_SSID=$(nmcli -g 802-11-wireless.ssid connection show pa-hotspot 2>/dev/null || true)
CUR_PASS=$(nmcli -s -g 802-11-wireless-security.psk connection show pa-hotspot 2>/dev/null || true)
if [ "$FORCE_HOTSPOT" != 1 ] && [ "$CUR_SSID" = "$PA_SSID" ] && [ "$CUR_PASS" = "$PA_WIFI_PASS" ]; then
  log "Hotspot '$PA_SSID' unchanged (FORCE_HOTSPOT=1 to recreate)"
  nmcli connection up pa-hotspot >/dev/null 2>&1 || true
else
  log "Creating hotspot '$PA_SSID' on $PA_AP_IFACE - SSH over this Wi-Fi will drop; reconnect via the hotspot or Ethernet"
  "$INSTALL_DIR/network/setup-hotspot.sh" "$PA_AP_IFACE" "$PA_SSID" "$PA_WIFI_PASS" pa-hotspot "$PA_AP_ADDR" "$PA_AP_BAND" "$PA_AP_CHANNEL" \
    || warn "hotspot setup failed - check: nmcli connection show pa-hotspot"
fi

sleep 3
if systemctl is-active -q pi-pa-core; then log "Service running"; else warn "service not running: journalctl -u pi-pa-core -e"; fi
cat <<DONE

==================== Pi PA core installed ====================
 Wi-Fi:        $PA_SSID   (password: $PA_WIFI_PASS)
 Web app:      http://$PA_HOSTNAME.local   or   http://$AP_IP
 Talk (mic):   https://$AP_IP   (accept the certificate warning once)
 Music folder: $MEDIA_DIR   (+ USB sticks mounted under /media)
 Output:       $DEFAULT_OUTPUT  - change any time in the web app (Output tab)
 Status:       pa-status      Logs: journalctl -u pi-pa-core -f
 Update:       re-run the same one-line command (settings are kept)
 Admin PIN:    ${ADMIN_PIN:-(none - re-run with ADMIN_PIN=1234 to lock controls)}
==============================================================
DONE
