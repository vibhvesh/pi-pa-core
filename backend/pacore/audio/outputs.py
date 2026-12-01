"""Output selection through PipeWire (pipewire-pulse) using `pactl`.

Every audio device is a *sink*: USB sound card, Bluetooth speaker (bluez),
the Pi 3/4 3.5 mm jack (bcm2835 Headphones) or HDMI. We classify sinks, pick
one (user preference or auto priority USB > Bluetooth > jack > HDMI), make it
the default sink and move already-playing streams (music + PTT) onto it."""
from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass
from typing import Optional

from ..config import get_logger
from ..runner import RunnerFn, run

log = get_logger("outputs")
KIND_PRIORITY = ["usb", "bluetooth", "jack", "hdmi", "other"]
KINDS = set(KIND_PRIORITY)
KIND_LABEL = {"usb": "USB sound card", "bluetooth": "Bluetooth speaker", "jack": "3.5 mm jack",
              "hdmi": "HDMI", "other": "Other"}


@dataclass
class Sink:
    name: str
    description: str
    kind: str
    state: str = ""

    def public(self) -> dict:
        return {**asdict(self), "label": KIND_LABEL[self.kind]}


def classify(s: dict) -> str:
    name = (s.get("name") or "").lower()
    props = {k: str(v).lower() for k, v in (s.get("properties") or {}).items()}
    card = props.get("alsa.card_name", "") + " " + props.get("device.product.name", "")
    desc = (s.get("description") or "").lower()
    if name.startswith("bluez") or props.get("device.api") == "bluez5" or "bluez" in props.get("device.bus", ""):
        return "bluetooth"
    if "hdmi" in name or "hdmi" in card or "hdmi" in desc:
        return "hdmi"
    if props.get("device.bus") == "usb" or ".usb-" in name or name.startswith("alsa_output.usb"):
        return "usb"
    if "headphones" in card or "bcm2835" in name or "bcm2835" in card or "headphones" in desc:
        return "jack"
    return "other"


def choose(sinks: list[Sink], preference: str) -> Optional[Sink]:
    """preference: 'auto' | a kind ('usb', 'bluetooth', ...) | an exact sink name.
    Falls back to auto priority if the preferred device is not present."""
    if not sinks:
        return None
    for s in sinks:
        if s.name == preference:
            return s
    if preference in KINDS:
        for s in sinks:
            if s.kind == preference:
                return s
    return sorted(sinks, key=lambda s: KIND_PRIORITY.index(s.kind))[0]


class OutputManager:
    def __init__(self, preference: str = "auto", runner: RunnerFn = run, on_change=None) -> None:
        self.preference = preference
        self.runner = runner
        self.on_change = on_change
        self.sinks: list[Sink] = []
        self.current: Optional[str] = None
        self.error: str = ""
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    async def detect(self) -> list[Sink]:
        rc, out = await self.runner(["pactl", "--format=json", "list", "sinks"])
        if rc != 0:
            self.error = out.strip()[:200] or f"pactl failed ({rc})"
            self.sinks = []
            return []
        try:
            data = json.loads(out or "[]")
        except ValueError:
            self.error = "pactl returned bad JSON"
            return self.sinks
        self.error = ""
        self.sinks = [Sink(d.get("name", ""), d.get("description", ""), classify(d), d.get("state", ""))
                      for d in data if d.get("name") and not d.get("name", "").endswith(".monitor")]
        return self.sinks

    async def apply(self) -> Optional[str]:
        """Detect sinks and route audio to the chosen one. Safe to call often."""
        async with self._lock:
            await self.detect()
            target = choose(self.sinks, self.preference)
            if not target:
                return None
            rc, cur = await self.runner(["pactl", "get-default-sink"])
            cur = cur.strip() if rc == 0 else ""
            if cur != target.name:
                await self.runner(["pactl", "set-default-sink", target.name])
                await self._move_streams(target.name)
                log.info("audio output -> %s (%s)", target.description, target.kind)
            changed = self.current != target.name
            self.current = target.name
            if changed and self.on_change:
                self.on_change()
            return target.name

    async def _move_streams(self, sink: str) -> None:
        rc, out = await self.runner(["pactl", "--format=json", "list", "sink-inputs"])
        if rc != 0:
            return
        try:
            for si in json.loads(out or "[]"):
                await self.runner(["pactl", "move-sink-input", str(si["index"]), sink])
        except (ValueError, KeyError):
            pass

    async def set_preference(self, pref: str) -> Optional[str]:
        self.preference = pref or "auto"
        return await self.apply()

    def start(self, interval: float = 5.0) -> None:
        async def loop():
            while True:
                try:
                    await self.apply()  # follows hot-plug: USB card plugged, BT speaker connects...
                except Exception:
                    log.exception("output apply failed")
                await asyncio.sleep(interval)
        self._task = asyncio.create_task(loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    def state(self) -> dict:
        cur = next((s for s in self.sinks if s.name == self.current), None)
        return {"preference": self.preference, "current": cur.public() if cur else None,
                "sinks": [s.public() for s in self.sinks], "error": self.error,
                "priority": KIND_PRIORITY[:-1]}
