"""Fake `pactl` + `bluetoothctl` for mock mode (laptop demo) and tests.
They behave like a Pi with a USB card, the 3.5 mm jack and HDMI; pairing the
fake speaker makes a bluez sink appear, like the real thing."""
from __future__ import annotations

import json


class FakeSystem:
    def __init__(self, usb: bool = True, jack: bool = True, hdmi: bool = True) -> None:
        self.sinks = []
        if usb:
            self.sinks.append({"name": "alsa_output.usb-C-Media_USB_Audio_Device-00.analog-stereo",
                               "description": "USB Audio Device Analog Stereo", "state": "IDLE",
                               "properties": {"device.bus": "usb", "alsa.card_name": "USB Audio Device"}})
        if jack:
            self.sinks.append({"name": "alsa_output.platform-bcm2835_audio.stereo-fallback",
                               "description": "Built-in Audio Stereo", "state": "SUSPENDED",
                               "properties": {"alsa.card_name": "bcm2835 Headphones"}})
        if hdmi:
            self.sinks.append({"name": "alsa_output.platform-fef00700.hdmi.hdmi-stereo",
                               "description": "Built-in Audio Digital Stereo (HDMI)", "state": "SUSPENDED",
                               "properties": {"alsa.card_name": "vc4-hdmi-0"}})
        self.default = self.sinks[0]["name"] if self.sinks else ""
        self.inputs = [{"index": 7}]
        self.moves: list[tuple[str, str]] = []
        self.bt = {"AA:BB:CC:DD:EE:01": {"name": "JBL Flip 5", "paired": False, "trusted": False,
                                         "connected": False, "visible": False, "icon": "audio-card"},
                   "AA:BB:CC:DD:EE:02": {"name": "Galaxy Phone", "paired": False, "trusted": False,
                                         "connected": False, "visible": False, "icon": "phone"}}
        self.calls: list[list[str]] = []
        self.bt_fail_pair = False

    def _bt_sink(self, mac: str) -> dict:
        return {"name": f"bluez_output.{mac.replace(':', '_')}.1", "description": self.bt[mac]["name"],
                "state": "RUNNING", "properties": {"device.api": "bluez5", "api.bluez5.address": mac}}

    async def __call__(self, cmd: list[str], timeout: float = 15, input: str | None = None) -> tuple[int, str]:
        self.calls.append(cmd)
        if cmd[0] == "pactl":
            return self._pactl(cmd[1:])
        if cmd[0] == "bluetoothctl":
            return self._btctl([c for c in cmd[1:] if c != "--timeout" and not c.isdigit()])
        return 127, "not found"

    def _pactl(self, a: list[str]) -> tuple[int, str]:
        if a[:3] == ["--format=json", "list", "sinks"]:
            return 0, json.dumps(self.sinks)
        if a[:3] == ["--format=json", "list", "sink-inputs"]:
            return 0, json.dumps(self.inputs)
        if a[0] == "get-default-sink":
            return 0, self.default + "\n"
        if a[0] == "set-default-sink":
            self.default = a[1]
            return 0, ""
        if a[0] == "move-sink-input":
            self.moves.append((a[1], a[2]))
            return 0, ""
        return 1, "unknown"

    def _btctl(self, a: list[str]) -> tuple[int, str]:
        if not a:
            return 1, ""
        c = a[0]
        if c == "show":
            return 0, "Controller 00:11:22:33:44:55 pi\n\tPowered: yes\n"
        if c == "power":
            return 0, "Changing power on succeeded\n"
        if c == "scan":
            for d in self.bt.values():
                d["visible"] = True
            return 0, "Discovery started\n"
        if c == "devices":
            return 0, "".join(f"Device {m} {d['name']}\n" for m, d in self.bt.items() if d["visible"] or d["paired"])
        mac = a[1] if len(a) > 1 else ""
        d = self.bt.get(mac)
        if d is None:
            return 1, f"Device {mac} not available\n"
        if c == "info":
            uuid = "\tUUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)\n" if d["icon"].startswith("audio") else ""
            yn = lambda b: "yes" if b else "no"
            return 0, (f"Device {mac} (public)\n\tName: {d['name']}\n\tIcon: {d['icon']}\n\tPaired: {yn(d['paired'])}\n"
                       f"\tTrusted: {yn(d['trusted'])}\n\tConnected: {yn(d['connected'])}\n{uuid}")
        if c == "pair":
            if self.bt_fail_pair:
                return 1, "Failed to pair: org.bluez.Error.AuthenticationFailed\n"
            d["paired"] = True
            return 0, "Pairing successful\n"
        if c == "trust":
            d["trusted"] = True
            return 0, "trust succeeded\n"
        if c == "connect":
            if not d["paired"] or not d["visible"]:
                return 1, "Failed to connect\n"
            d["connected"] = True
            if d["icon"].startswith("audio") and not any(s["name"].startswith(f"bluez_output.{mac.replace(':', '_')}") for s in self.sinks):
                self.sinks.append(self._bt_sink(mac))
            return 0, "Connection successful\n"
        if c in ("disconnect", "remove"):
            d["connected"] = False
            if c == "remove":
                d["paired"] = d["trusted"] = False
            self.sinks = [s for s in self.sinks if not s["name"].startswith(f"bluez_output.{mac.replace(':', '_')}")]
            return 0, "Successful\n"
        return 1, "Invalid command\n"

    def speaker_power(self, mac: str, on: bool) -> None:
        """Simulate the speaker being switched off/on (drops / allows connection)."""
        d = self.bt[mac]
        d["visible"] = on
        if not on:
            self._btctl(["disconnect", mac])
