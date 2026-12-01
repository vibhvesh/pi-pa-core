"""PTT priority arbiter: exactly one live talker at a time, and PTT always beats
music. On the first frame of a talk: tell the playback engine (pause or duck),
play the chime, open the voice output. On release (or 3 s silence / max time):
close voice, wait a short tail, then let the engine resume music and play any
schedule that fired during the talk."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

from ..config import Settings, get_logger
from ..events import EventHub
from .voice import BaseVoiceOut, make_chime

log = get_logger("arbiter")
SILENCE_TIMEOUT_S = 3.0
TAIL_S = 0.6
Hook = Callable[[], Awaitable[None]]


async def _noop() -> None:
    return None


@dataclass
class Talker:
    id: str
    name: str
    origin: str
    started: float = field(default_factory=time.monotonic)
    last_frame: float = field(default_factory=time.monotonic)
    bytes: int = 0

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "origin": self.origin,
                "seconds": round(time.monotonic() - self.started, 1)}


class PriorityArbiter:
    def __init__(self, voice: BaseVoiceOut, settings: Settings, events: EventHub) -> None:
        self.voice, self.s, self.events = voice, settings, events
        self.talker: Optional[Talker] = None
        self.on_ptt_start: Hook = _noop   # set by PlaybackEngine
        self.on_ptt_end: Hook = _noop
        self._lock = asyncio.Lock()
        self._watch: Optional[asyncio.Task] = None
        self._end_task: Optional[asyncio.Task] = None
        self._chime = make_chime(settings.voice_rate) if settings.chime else b""
        self.log: list[dict] = []
        self.ptt_active = False  # True from acquire until music has been handed back

    @property
    def busy(self) -> bool:
        return self.talker is not None

    def start(self) -> None:
        self._watch = asyncio.create_task(self._watchdog())

    async def stop(self) -> None:
        if self._watch:
            self._watch.cancel()
        if self.talker:
            await self.release(self.talker.id, "shutdown")

    def state(self) -> dict:
        return {"talker": self.talker.public() if self.talker else None, "recent": self.log[-10:]}

    async def acquire(self, tid: str, name: str, origin: str = "web") -> bool:
        async with self._lock:
            if self.talker:
                return self.talker.id == tid
            self.talker = Talker(tid, (name or "?")[:40], origin)
            if self._end_task and not self._end_task.done():
                self._end_task.cancel()  # back-to-back talkers: music stays paused/ducked
            if not self.ptt_active:
                self.ptt_active = True
                await self.on_ptt_start()
            await self.voice.open()
            if self._chime:
                await self.voice.write(self._chime)
            log.info("PTT -> %s", self.talker.name)
            self.events.publish("floor", self.state())
            return True

    async def feed(self, tid: str, pcm: bytes) -> bool:
        t = self.talker
        if not t or t.id != tid:
            return False
        t.last_frame = time.monotonic()
        t.bytes += len(pcm)
        await self.voice.write(pcm)
        return True

    async def release(self, tid: str, reason: str = "release") -> None:
        async with self._lock:
            t = self.talker
            if not t or t.id != tid:
                return
            self.talker = None
            await self.voice.close()
            secs = round(t.bytes / 2 / self.s.voice_rate, 1)
            self.log = (self.log + [{"name": t.name, "origin": t.origin, "seconds": secs, "reason": reason,
                                     "at": time.strftime("%H:%M:%S")}])[-50:]
            log.info("PTT released by %s (%s, %.1fs)", t.name, reason, secs)
            self.events.publish("floor", self.state())
            self._end_task = asyncio.create_task(self._hand_back())

    async def _hand_back(self) -> None:
        await asyncio.sleep(TAIL_S)
        async with self._lock:
            if self.talker or not self.ptt_active:
                return
            self.ptt_active = False
        await self.on_ptt_end()

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            t = self.talker
            if not t:
                continue
            now = time.monotonic()
            if now - t.last_frame > SILENCE_TIMEOUT_S:
                await self.release(t.id, "silence")
            elif now - t.started > self.s.max_talk_seconds:
                await self.release(t.id, "max-time")
