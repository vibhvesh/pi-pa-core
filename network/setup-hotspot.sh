#!/usr/bin/env bash
# Create/replace a NetworkManager Wi-Fi hotspot (AP + DHCP + DNS via NM's dnsmasq, 'shared' mode).
# usage: setup-hotspot.sh <iface> <ssid> <password> [con-name] [ip/prefix] [band bg|a] [channel]
set -euo pipefail
IFACE=${1:?iface}; SSID=${2:?ssid}; PASS=${3:?password}
CON=${4:-pa-hotspot}; ADDR=${5:-10.42.0.1/24}; BAND=${6:-bg}; CHAN=${7:-6}
[ ${#PASS} -ge 8 ] || { echo "Wi-Fi password must be >= 8 chars"; exit 1; }

MAC=$(cat "/sys/class/net/$IFACE/address" 2>/dev/null || true)
nmcli -t -f NAME connection show | grep -qx "$CON" && nmcli connection delete "$CON" >/dev/null

# Make sure no client profile grabs the AP radio
nmcli -t -f NAME,TYPE,DEVICE connection show | awk -F: -v d="$IFACE" '$2=="802-11-wireless" && $3==d {print $1}' | while IFS= read -r c; do
  [ "$c" = "$CON" ] || nmcli connection down "$c" >/dev/null 2>&1 || true
done

# Bind by MAC when known (survives wlanX renames when USB dongles are added), else by name.
if [ -n "$MAC" ]; then BIND=(802-11-wireless.mac-address "$MAC"); else BIND=(ifname "$IFACE"); fi
nmcli connection add type wifi con-name "$CON" "${BIND[@]}" ssid "$SSID" \
  connection.autoconnect yes connection.autoconnect-priority 100 \
  802-11-wireless.mode ap 802-11-wireless.band "$BAND" 802-11-wireless.channel "$CHAN" \
  802-11-wireless.powersave 2 \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASS" wifi-sec.proto rsn \
  wifi-sec.pairwise ccmp wifi-sec.group ccmp wifi-sec.pmf 1 \
  ipv4.method shared ipv4.addresses "$ADDR" ipv6.method disabled >/dev/null
nmcli connection up "$CON" >/dev/null && echo "hotspot '$SSID' up on $IFACE ($ADDR)"
