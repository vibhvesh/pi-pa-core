#!/usr/bin/env bash
# Quick health report: service, hotspot, audio outputs, Bluetooth, library.
PORT=$(sed -n 's/^PA_HTTP_PORT=//p' /etc/pi-pa-core/pa.env 2>/dev/null); PORT=${PORT:-80}
B="http://127.0.0.1:$PORT"
j() { curl -fsS --max-time 5 "$B$1" 2>/dev/null; }
echo "== service";  systemctl is-active pi-pa-core 2>/dev/null || echo "(not installed)"
echo "== hotspot";  nmcli -t -f NAME,DEVICE,STATE connection show --active 2>/dev/null | grep pa-hotspot || echo "hotspot DOWN"
echo "== clients";  for i in $(iw dev 2>/dev/null | awk '/Interface/{print $2}'); do n=$(iw dev "$i" station dump 2>/dev/null | grep -c Station); echo "$i: $n"; done
echo "== outputs";  j /api/outputs | python3 -c 'import json,sys
d=json.load(sys.stdin); c=d["current"]
print("preference:", d["preference"], "| playing on:", c["label"] if c else "NONE", "|", d.get("error") or "")
[print(" -", s["kind"], s["name"]) for s in d["sinks"]]' 2>/dev/null || echo "API not reachable"
echo "== bluetooth"; j /api/bluetooth | python3 -c 'import json,sys
d=json.load(sys.stdin); print("powered:", d["powered"], "| remembered:", d["remembered"])
[print(" -", x["mac"], x["name"], "connected" if x["connected"] else "") for x in d["devices"] if x["paired"]]' 2>/dev/null
echo "== library";  j /api/library/stats; echo
echo "== player";   j /api/player | python3 -c 'import json,sys
d=json.load(sys.stdin); c=d["current"]; print((c or {}).get("title","-"), "| layer:", d["layer"], "| queue:", len(d["queue"]["items"]))' 2>/dev/null
