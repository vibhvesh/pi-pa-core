"""Dependency-free PCM16 mono resampler (linear interpolation). Good enough
for speech; lets clients send 8/16/44.1/48 kHz while the PA runs at 12 kHz."""
from __future__ import annotations

from array import array


class Resampler:
    """Streaming: keeps fractional position + last sample between chunks."""

    def __init__(self, src_rate: int, dst_rate: int) -> None:
        self.src, self.dst = int(src_rate), int(dst_rate)
        self.step = self.src / self.dst
        self.pos = 0.0
        self.last = 0

    def process(self, pcm: bytes) -> bytes:
        if self.src == self.dst:
            return pcm
        x = array("h")
        x.frombytes(pcm[: len(pcm) // 2 * 2])
        n = len(x)
        if n == 0:
            return b""
        out = array("h")
        pos = self.pos
        while pos < n:
            i = int(pos)
            frac = pos - i
            a = self.last if i == 0 else x[i - 1]
            b = x[i]
            # pos is offset by one sample (index -1 == previous chunk's last sample)
            out.append(int(a + (b - a) * frac))
            pos += self.step
        self.pos = pos - n
        self.last = x[-1]
        return out.tobytes()
