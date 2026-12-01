"""Music player backends.

* MpvPlayer  - real playback through mpv (JSON IPC over a unix socket).
* MockPlayer - no sound; simulates track length so the whole stack can run on a laptop/CI.

Both expose the same async API; the PlaybackEngine never knows which one it has.
mpv plays to PipeWire (`--ao=pulse`, default sink) so the OutputManager can move
it between USB / Bluetooth / jack / HDMI at runtime."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

from ..config import Settings, get_logger

log = get_logger("player")
EndCallback = Callable[[str], Awaitable[None]]  # arg: reason ("eof" | "error")


class BasePlayer:
    def __init__(self) -> None:
        self.on_end: Optional[EndCallback] = None
        self.source: Optional[str] = None
        self.playing = False
        self.paused = False
        self.volume = 80
        self._fade_task: Optional[asyncio.Task] = None

    # lifecycle
    async def start(self) -> None: ...
    async def close(self) -> None: ...

    # transport
    async def play(self, source: str, duration_hint: float | None = None, start: float = 0.0) -> None: raise NotImplementedError
    async def pause(self) -> None: raise NotImplementedError
    async def resume(self) -> None: raise NotImplementedError
    async def stop(self) -> None: raise NotImplementedError
    async def set_volume(self, vol: int) -> None: raise NotImplementedError
    async def position(self) -> float | None: return None

    async def fade_to(self, target: int, ms: int = 400, steps: int = 8) -> None:
        """Smooth volume ramp (used for ducking)."""
        start = self.volume
        target = max(0, min(100, int(target)))
        if ms <= 0 or start == target:
            await self.set_volume(target)
            return
        for i in range(1, steps + 1):
            await self.set_volume(round(start + (target - start) * i / steps))
            await asyncio.sleep(ms / 1000 / steps)

    def state(self) -> dict:
        return {"source": self.source, "playing": self.playing, "paused": self.paused, "volume": self.volume}

    async def _emit_end(self, reason: str) -> None:
        self.playing, self.paused = False, False
        if self.on_end:
            try:
                await self.on_end(reason)
            except Exception:  # never let a callback kill the player loop
                log.exception("on_end callback failed")


class MockPlayer(BasePlayer):
    """Pretends to play. Track length = duration_hint (capped) or default_seconds."""

    def __init__(self, default_seconds: float = 5.0, max_seconds: float | None = None) -> None:
        super().__init__()
        self.default_seconds = default_seconds
        self.max_seconds = max_seconds
        self._task: Optional[asyncio.Task] = None
        self._remaining = 0.0
        self._started_at = 0.0
        self.history: list[str] = []
        self.last_start = 0.0
        self._length_total = 0.0

    async def play(self, source: str, duration_hint: float | None = None, start: float = 0.0) -> None:
        await self._cancel()
        length = duration_hint or self.default_seconds
        if self.max_seconds is not None:
            length = min(length, self.max_seconds)
        length = max(0.05, length - start)
        self.last_start = start
        self.source, self.playing, self.paused = source, True, False
        self.history.append(source)
        self._remaining = length
        self._length_total = length
        self._spawn()
        log.info("[mock] play %s (%.1fs)", source, length)

    def _spawn(self) -> None:
        self._started_at = time.monotonic()
        self._task = asyncio.create_task(self._run(self._remaining))

    async def _run(self, secs: float) -> None:
        try:
            await asyncio.sleep(secs)
        except asyncio.CancelledError:
            return
        self._task = None
        await self._emit_end("eof")

    async def _cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def pause(self) -> None:
        if self.playing and not self.paused:
            self._remaining -= time.monotonic() - self._started_at
            await self._cancel()
            self.paused = True

    async def resume(self) -> None:
        if self.playing and self.paused:
            self.paused = False
            self._spawn()

    async def stop(self) -> None:
        await self._cancel()
        self.source, self.playing, self.paused = None, False, False

    async def set_volume(self, vol: int) -> None:
        self.volume = max(0, min(100, int(vol)))

    async def position(self) -> float | None:
        if not self.playing:
            return None
        running = 0.0 if self.paused else time.monotonic() - self._started_at
        return round(self.last_start + (self._length_total - self._remaining) + running, 2)

    async def close(self) -> None:
        await self._cancel()


class MpvPlayer(BasePlayer):
    """Long-running `mpv --idle` controlled over JSON IPC. Restarts mpv if it dies."""

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.s = settings
        self.sock_path = str(settings.run_dir / "mpv.sock")
        self._pending_seek = 0.0
        self.proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._req = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._events_task: Optional[asyncio.Task] = None
        self._loading = False
        self.volume = settings.music_volume

    async def start(self) -> None:
        if not shutil.which("mpv"):
            raise RuntimeError("mpv not installed (apt install mpv) - or set PA_MOCK_AUDIO=1")
        Path(self.sock_path).parent.mkdir(parents=True, exist_ok=True)
        try:
            os.unlink(self.sock_path)
        except FileNotFoundError:
            pass
        args = ["mpv", "--idle=yes", "--no-video", "--no-terminal", "--really-quiet",
                f"--input-ipc-server={self.sock_path}", f"--volume={self.volume}",
                "--cache=yes", "--demuxer-max-bytes=8MiB", "--network-timeout=10"]
        extra = os.environ.get("PA_MPV_EXTRA_ARGS", "").split()  # e.g. "--ao=null" for testing
        if not any(a.startswith("--ao") for a in extra):
            args += ["--ao=pulse", "--audio-client-name=pa-music"]  # PipeWire default sink
        args += extra
        self.proc = await asyncio.create_subprocess_exec(*args)
        for _ in range(50):  # wait up to 5 s for the socket
            if os.path.exists(self.sock_path):
                break
            await asyncio.sleep(0.1)
        self._reader, self._writer = await asyncio.open_unix_connection(self.sock_path)
        self._events_task = asyncio.create_task(self._event_loop())
        await self.cmd("observe_property", 1, "pause")
        log.info("mpv started (pid %s)", self.proc.pid)

    async def close(self) -> None:
        if self._events_task:
            self._events_task.cancel()
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 3)
            except asyncio.TimeoutError:
                self.proc.kill()

    async def cmd(self, *command, timeout: float = 5.0):
        if not self._writer:
            raise RuntimeError("mpv not connected")
        self._req += 1
        rid = self._req
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._writer.write((json.dumps({"command": list(command), "request_id": rid}) + "\n").encode())
        await self._writer.drain()
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)

    async def _event_loop(self) -> None:
        assert self._reader
        while True:
            line = await self._reader.readline()
            if not line:
                log.error("mpv IPC closed - restarting mpv")
                self.playing = False
                await asyncio.sleep(1)
                asyncio.create_task(self._restart())
                return
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            rid = msg.get("request_id")
            if rid in self._pending:
                fut = self._pending[rid]
                if not fut.done():
                    fut.set_result(msg)
                continue
            ev = msg.get("event")
            if ev == "end-file":
                reason = msg.get("reason")
                if reason in ("eof", "error") and not self._loading:
                    asyncio.create_task(self._emit_end(reason))
            elif ev == "file-loaded":
                self._loading = False
                if self._pending_seek:  # resume position (version-independent: seek after load)
                    off, self._pending_seek = self._pending_seek, 0.0
                    asyncio.create_task(self.cmd("seek", off, "absolute"))
            elif ev == "property-change" and msg.get("name") == "pause":
                self.paused = bool(msg.get("data"))

    async def _restart(self) -> None:
        try:
            await self.close()
            await self.start()
        except Exception:
            log.exception("mpv restart failed")

    async def play(self, source: str, duration_hint: float | None = None, start: float = 0.0) -> None:
        self._pending_seek = start
        self._loading = True  # suppress the end-file(stop) of the previous track
        self.source, self.playing = source, True
        await self.cmd("loadfile", source, "replace")
        await self.cmd("set_property", "pause", False)
        self._loading = False

    async def pause(self) -> None:
        await self.cmd("set_property", "pause", True)
        self.paused = True

    async def resume(self) -> None:
        await self.cmd("set_property", "pause", False)
        self.paused = False

    async def stop(self) -> None:
        self._loading = True
        await self.cmd("stop")
        self._loading = False
        self.source, self.playing, self.paused = None, False, False

    async def set_volume(self, vol: int) -> None:
        self.volume = max(0, min(100, int(vol)))
        await self.cmd("set_property", "volume", self.volume)

    async def position(self) -> float | None:
        r = await self.cmd("get_property", "time-pos")
        return r.get("data") if r.get("error") == "success" else None


def make_player(settings: Settings) -> BasePlayer:
    if settings.mock_audio:
        p = MockPlayer(default_seconds=float(os.environ.get("PA_MOCK_TRACK_S", "8")),
                       max_seconds=float(os.environ.get("PA_MOCK_TRACK_MAX_S", "30")))
        p.volume = settings.music_volume
        return p
    return MpvPlayer(settings)
