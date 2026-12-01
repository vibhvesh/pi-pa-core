"""Bluetooth speaker management via `bluetoothctl` (BlueZ). PipeWire/WirePlumber
then exposes a connected speaker as a `bluez_output.*` sink automatically.

scan -> pair -> trust -> connect; the chosen speaker is remembered (settings
table) and reconnected automatically when it is switched back on."""
from __future__ import annotations

import asyncio
import re
from typing import Callable, Optional

from ..config import get_logger
from ..runner import RunnerFn, run

log = get_logger("bluetooth")
MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
AUDIO_SINK_UUID = "0000110b"


def valid_mac(mac: str) -> str:
    mac = mac.upper()
    if not MAC_RE.match(mac):
        raise ValueError("bad Bluetooth address")
    return mac


def parse_devices(out: str) -> list[tuple[str, str]]:
    res = []
    for line in out.splitlines():
        m = re.match(r"^\s*Device ([0-9A-Fa-f:]{17}) (.*)$", line.strip())
        if m:
            res.append((m.group(1).upper(), m.group(2).strip()))
    return res


def parse_info(out: str) -> dict:
    d = {"name": "", "paired": False, "trusted": False, "connected": False, "icon": "", "audio": False}
    for line in out.splitlines():
        line = line.strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        kl = k.lower()
        if kl in ("name", "alias") and not d["name"]:
            d["name"] = v
        elif kl in ("paired", "trusted", "connected"):
            d[kl] = v.lower() == "yes"
        elif kl == "icon":
            d["icon"] = v
        elif kl == "uuid" and AUDIO_SINK_UUID in v.lower():
            d["audio"] = True
    if d["icon"].startswith("audio"):
        d["audio"] = True
    return d


class BluetoothManager:
    def __init__(self, runner: RunnerFn = run, get_saved: Callable[[], Optional[str]] = lambda: None,
                 save: Callable[[Optional[str]], None] = lambda m: None, on_change=None,
                 reconnect_s: int = 20) -> None:
        self.runner, self.get_saved, self.save, self.on_change = runner, get_saved, save, on_change
        self.reconnect_s = reconnect_s
        self.scanning = False
        self.busy: Optional[str] = None
        self.last_error = ""
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    async def ctl(self, *args: str, timeout: float = 20) -> tuple[int, str]:
        return await self.runner(["bluetoothctl", *args], timeout=timeout)

    async def powered(self) -> bool:
        rc, out = await self.ctl("show", timeout=5)
        return rc == 0 and bool(re.search(r"Powered:\s*yes", out))

    async def devices(self) -> list[dict]:
        rc, out = await self.ctl("devices", timeout=5)
        if rc != 0:
            return []
        saved = self.get_saved()
        res = []
        for mac, name in parse_devices(out):
            _, info = await self.ctl("info", mac, timeout=5)
            d = parse_info(info)
            d.update(mac=mac, name=d["name"] or name, remembered=(mac == saved))
            res.append(d)
        res.sort(key=lambda d: (not d["remembered"], not d["connected"], not d["audio"], d["name"]))
        return res

    async def scan(self, seconds: int = 8) -> list[dict]:
        async with self._lock:
            self.scanning = True
            try:
                await self.ctl("power", "on", timeout=5)
                await self.ctl("--timeout", str(seconds), "scan", "on", timeout=seconds + 5)
            finally:
                self.scanning = False
        return await self.devices()

    async def connect(self, mac: str) -> dict:
        """Pair (if needed), trust, connect and remember the speaker."""
        mac = valid_mac(mac)
        async with self._lock:
            self.busy, self.last_error = mac, ""
            try:
                await self.ctl("power", "on", timeout=5)
                _, info = await self.ctl("info", mac, timeout=5)
                d = parse_info(info)
                if not d["paired"]:
                    rc, out = await self.ctl("--timeout", "25", "pair", mac, timeout=30)
                    if rc != 0 and "AlreadyExists" not in out:
                        self.last_error = "pairing failed - put the speaker in pairing mode and retry"
                        log.warning("pair %s failed: %s", mac, out.strip()[-200:])
                if not d["trusted"]:
                    await self.ctl("trust", mac, timeout=5)
                rc, out = await self.ctl("--timeout", "15", "connect", mac, timeout=20)
                _, info = await self.ctl("info", mac, timeout=5)
                d = parse_info(info)
                if d["connected"]:
                    self.save(mac)
                    self.last_error = ""
                    log.info("bluetooth speaker connected: %s %s", mac, d["name"])
                elif not self.last_error:
                    self.last_error = "could not connect - is the speaker on and in range?"
            finally:
                self.busy = None
        if self.on_change:
            self.on_change()
        return {**d, "mac": mac, "error": self.last_error}

    async def disconnect(self, mac: str) -> None:
        await self.ctl("disconnect", valid_mac(mac), timeout=10)
        if self.on_change:
            self.on_change()

    async def forget(self, mac: str) -> None:
        mac = valid_mac(mac)
        await self.ctl("remove", mac, timeout=10)
        if self.get_saved() == mac:
            self.save(None)
        if self.on_change:
            self.on_change()

    async def reconnect_once(self) -> bool:
        """Reconnect the remembered speaker if it is not connected. Returns True if it is connected now."""
        mac = self.get_saved()
        if not mac or self._lock.locked():
            return False
        _, info = await self.ctl("info", mac, timeout=5)
        if parse_info(info)["connected"]:
            return True
        rc, _ = await self.ctl("--timeout", "8", "connect", mac, timeout=12)
        _, info = await self.ctl("info", mac, timeout=5)
        ok = parse_info(info)["connected"]
        if ok:
            log.info("remembered speaker %s reconnected", mac)
            if self.on_change:
                self.on_change()
        return ok

    def start(self) -> None:
        async def loop():
            while True:
                await asyncio.sleep(self.reconnect_s)
                try:
                    await self.reconnect_once()
                except Exception:
                    log.exception("bt reconnect")
        self._task = asyncio.create_task(loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def state(self) -> dict:
        return {"powered": await self.powered(), "scanning": self.scanning, "busy": self.busy,
                "remembered": self.get_saved(), "error": self.last_error, "devices": await self.devices()}
