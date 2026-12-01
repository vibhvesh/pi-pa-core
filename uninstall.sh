#!/usr/bin/env bash
# Remove the Pi PA core service, hotspot and config. Music and data are kept unless PURGE=1.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
INSTALL_DIR="${INSTALL_DIR:-/opt/pi-pa-core}"
systemctl disable --now pi-pa-core 2>/dev/null || true
rm -f /etc/systemd/system/pi-pa-core.service /usr/local/bin/pa-status
systemctl daemon-reload
nmcli connection delete pa-hotspot 2>/dev/null || true
rm -f /etc/NetworkManager/dnsmasq-shared.d/pa-core.conf \
      /etc/wireplumber/bluetooth.lua.d/80-pa-headless.lua /etc/wireplumber/wireplumber.conf.d/80-pa-headless.conf
if [ "${PURGE:-0}" = 1 ]; then
  rm -rf /etc/pi-pa-core /var/lib/pi-pa-core "$INSTALL_DIR"
  echo "Purged app, config and data (music folder kept)."
else
  echo "Removed service + hotspot. Kept $INSTALL_DIR, /etc/pi-pa-core, /var/lib/pi-pa-core (PURGE=1 to delete)."
fi
