"""Native PTT ingest over WebSocket (/ws/ptt).

Protocol (text frames are JSON, binary frames are audio):
  C->S {"t":"hello","name":"Ravi","pin":"","format":"pcm16","rate":12000}
  S->C {"t":"welcome","id":"ab12cd","rate":12000,"floor":{...}}
  C->S {"t":"claim"}             S->C {"t":"granted"} | {"t":"busy","by":"Asha"}
  C->S <binary>                  PCM16LE mono @ hello.rate   (format=pcm16)
                                 or container chunks (format=webm|ogg|mp4) -> ffmpeg
  C->S {"t":"release"}           S->C {"t":"released"}
  C->S {"t":"ping"}              S->C {"t":"pong"}
  S->C {"t":"floor","floor":{...}} whenever anyone starts/stops talking
The session logic is transport-agnostic (send callback) so it is unit-testable."""
from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from typing import Awaitable, Callable, Optional

from .audio.arbiter import PriorityArbiter
from .config import Settings, get_logger
from .resample import Resampler

log = get_logger("ptt")
Send = Callable[[dict], Awaitable[None]]
CONTAINER_FORMATS = ("webm", "ogg", "mp4", "opus")


class FfmpegDecoder:
    """Decodes a compressed stream (MediaRecorder webm/opus, ogg, mp4/aac) to PCM."""

    def __init__(self, rate: int, on_pcm: Callable[[bytes], Awaitable[None]]) -> None:
        self.rate, self.on_pcm = rate, on_pcm
        self.proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg missing")
        self.proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-loglevel", "error", "-fflags", "nobuffer", "-i", "pipe:0",
            "-f", "s16le", "-ac", "1", "-ar", str(self.rate), "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        assert self.proc and self.proc.stdout
        while True:
            chunk = await self.proc.stdout.read(1920)
            if not chunk:
                return
            await self.on_pcm(chunk)

    async def write(self, data: bytes) -> None:
        if self.proc and self.proc.stdin:
            self.proc.stdin.write(data)
            await self.proc.stdin.drain()

    async def close(self) -> None:
        if self.proc and self.proc.stdin:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 3)
            except asyncio.TimeoutError:
                self.proc.kill()
        if self._reader:
            try:
                await asyncio.wait_for(self._reader, 1)
            except Exception:
                pass


class PttSession:
    def __init__(self, floor: PriorityArbiter, settings: Settings, send: Send) -> None:
        self.floor, self.s, self.send = floor, settings, send
        self.id = uuid.uuid4().hex[:6]
        self.name = "Guest"
        self.authed = not settings.ptt_pin
        self.format = "pcm16"
        self.resampler = Resampler(settings.voice_rate, settings.voice_rate)
        self.decoder: Optional[FfmpegDecoder] = None
        self.talking = False

    async def on_text(self, raw: str) -> None:
        try:
            m = json.loads(raw)
        except ValueError:
            return await self.send({"t": "error", "msg": "bad json"})
        t = m.get("t")
        if t == "hello":
            self.name = str(m.get("name") or "Guest")[:32]
            if self.s.ptt_pin and m.get("pin") != self.s.ptt_pin:
                return await self.send({"t": "error", "msg": "wrong PIN"})
            self.authed = True
            self.format = str(m.get("format") or "pcm16")
            rate = int(m.get("rate") or self.s.voice_rate)
            if not 4000 <= rate <= 96000:
                return await self.send({"t": "error", "msg": "bad rate"})
            self.resampler = Resampler(rate, self.s.voice_rate)
            await self.send({"t": "welcome", "id": self.id, "rate": self.s.voice_rate, "floor": self.floor.state()["talker"]})
        elif t == "claim":
            await self.claim()
        elif t == "release":
            await self.release()
        elif t == "ping":
            await self.send({"t": "pong"})

    async def claim(self) -> None:
        if not self.authed:
            return await self.send({"t": "error", "msg": "say hello (PIN) first"})
        if await self.floor.acquire(self.id, self.name, "web"):
            self.talking = True
            if self.format in CONTAINER_FORMATS:
                self.decoder = FfmpegDecoder(self.s.voice_rate, lambda pcm: self.floor.feed(self.id, pcm))
                try:
                    await self.decoder.start()
                except RuntimeError as e:
                    await self.release()
                    return await self.send({"t": "error", "msg": str(e)})
            await self.send({"t": "granted"})
        else:
            cur = self.floor.talker
            await self.send({"t": "busy", "by": cur.name if cur else "?"})

    async def on_binary(self, data: bytes) -> None:
        if not self.talking:
            return
        if self.decoder:
            await self.decoder.write(data)
        else:
            if not await self.floor.feed(self.id, self.resampler.process(data)):
                self.talking = False  # timed out / pre-empted
                await self.send({"t": "released", "reason": "lost floor"})

    async def release(self) -> None:
        if self.decoder:
            await self.decoder.close()
            self.decoder = None
        if self.talking:
            self.talking = False
            await self.floor.release(self.id)
        await self.send({"t": "released"})

    async def close(self) -> None:
        if self.talking or self.decoder:
            try:
                await self.release()
            except Exception:
                pass
