"""Live voice output (PTT) as raw PCM16LE mono.

PacatVoiceOut pipes PCM into `pacat` (PipeWire/pulse), which plays on the
current default sink (USB / Bluetooth / jack / HDMI) and mixes with music."""
from __future__ import annotations

import asyncio
import math
import shutil
import struct
from typing import Optional

from ..config import Settings, get_logger

log = get_logger("voice")


def make_chime(rate: int, ms: int = 450) -> bytes:
    """Two-tone 'ding-dong' attention chime, generated (no asset files needed)."""
    out = bytearray()
    half = int(rate * ms / 2000)
    for freq in (880.0, 660.0):
        for i in range(half):
            env = min(1.0, i / (rate * 0.01)) * (1 - i / half) ** 1.5
            out += struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * freq * i / rate)))
    return bytes(out)


class BaseVoiceOut:
    def __init__(self, rate: int) -> None:
        self.rate = rate
        self.open_ = False
        self.bytes_written = 0

    async def open(self) -> None: ...
    async def write(self, pcm: bytes) -> None: ...
    async def close(self) -> None: ...


class MockVoiceOut(BaseVoiceOut):
    def __init__(self, rate: int) -> None:
        super().__init__(rate)
        self.sessions = 0
        self.last_session_bytes = 0

    async def open(self) -> None:
        self.open_ = True
        self.sessions += 1
        self.last_session_bytes = 0

    async def write(self, pcm: bytes) -> None:
        if self.open_:
            self.bytes_written += len(pcm)
            self.last_session_bytes += len(pcm)

    async def close(self) -> None:
        self.open_ = False


class PacatVoiceOut(BaseVoiceOut):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings.voice_rate)
        self.proc: Optional[asyncio.subprocess.Process] = None

    async def open(self) -> None:
        if self.proc and self.proc.returncode is None:
            return
        if not shutil.which("pacat"):
            raise RuntimeError("pacat missing (apt install pulseaudio-utils)")
        self.proc = await asyncio.create_subprocess_exec(
            "pacat", "--playback", "--raw", "--format=s16le", "--channels=1", f"--rate={self.rate}",
            "--latency-msec=80", "--client-name=pa-ptt", "--stream-name=PTT",
            stdin=asyncio.subprocess.PIPE)
        self.open_ = True

    async def write(self, pcm: bytes) -> None:
        if not self.proc or not self.proc.stdin:
            return
        try:
            self.proc.stdin.write(pcm)
            await self.proc.stdin.drain()
            self.bytes_written += len(pcm)
        except (BrokenPipeError, ConnectionResetError):
            log.warning("pacat pipe closed")
            self.proc = None

    async def close(self) -> None:
        p, self.proc, self.open_ = self.proc, None, False
        if p and p.stdin:
            try:
                p.stdin.close()
                await asyncio.wait_for(p.wait(), 3)  # let the buffer drain
            except Exception:
                p.kill()


def make_voice_out(settings: Settings) -> BaseVoiceOut:
    return MockVoiceOut(settings.voice_rate) if settings.mock_audio else PacatVoiceOut(settings)
