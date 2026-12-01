-- /etc/wireplumber/bluetooth.lua.d/80-pa-headless.lua  (WirePlumber 0.4 - Raspberry Pi OS Bookworm)
-- Without a desktop login, WirePlumber would only enable Bluetooth audio for an
-- "active seat" user. The PA runs headless as a lingering user, so turn that off.
bluez_monitor.properties["with-logind"] = false
