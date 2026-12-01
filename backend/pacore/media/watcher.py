"""Keeps the index fresh: periodic rescan, rescan when a USB/SD reader is
(un)mounted under /media, and (optionally) inotify on the media roots."""
from __future__ import annotations

import asyncio
import os
from typing import Callable, Optional

from ..config import get_logger
from .index import MediaIndex, mounts_under

log = get_logger("watcher")

try:
    from inotify_simple import INotify, flags  # type: ignore
except Exception:  # pragma: no cover
    INotify = None

MAX_WATCHES = 4000


class MediaWatcher:
    def __init__(self, index: MediaIndex, rescan_minutes: int, use_inotify: bool,
                 on_change: Optional[Callable[[], None]] = None, debounce: float = 4.0) -> None:
        self.index, self.rescan_minutes, self.use_inotify = index, rescan_minutes, use_inotify and INotify is not None
        self.on_change, self.debounce = on_change, debounce
        self._tasks: list[asyncio.Task] = []
        self._dirty = asyncio.Event()
        self._ino = None

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._periodic()), asyncio.create_task(self._mounts()),
                       asyncio.create_task(self._worker())]
        if self.use_inotify:
            self._tasks.append(asyncio.create_task(self._inotify()))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()

    def trigger(self) -> None:
        self._dirty.set()

    async def rescan(self):
        res = await asyncio.to_thread(self.index.scan)
        if self.on_change:
            self.on_change()
        return res

    async def _worker(self) -> None:
        while True:
            await self._dirty.wait()
            await asyncio.sleep(self.debounce)  # coalesce bursts (copying a whole folder)
            self._dirty.clear()
            try:
                await self.rescan()
                if self.use_inotify:
                    self._rewatch()
            except Exception:
                log.exception("rescan failed")

    async def _periodic(self) -> None:
        while True:
            await asyncio.sleep(max(1, self.rescan_minutes) * 60)
            self.trigger()

    async def _mounts(self) -> None:
        last = mounts_under(self.index.mount_base, self.index.mounts_file)
        while True:
            await asyncio.sleep(5)
            cur = mounts_under(self.index.mount_base, self.index.mounts_file)
            if cur != last:
                log.info("mounts changed: %s", cur)
                last = cur
                self.trigger()

    def _rewatch(self) -> None:
        if not self._ino:
            return
        mask = flags.CREATE | flags.DELETE | flags.MOVED_TO | flags.MOVED_FROM | flags.CLOSE_WRITE
        n = 0
        for root in self.index.roots():
            for dirpath, dirnames, _ in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                try:
                    self._ino.add_watch(dirpath, mask)
                    n += 1
                except OSError:
                    pass
                if n >= MAX_WATCHES:
                    log.warning("inotify watch limit reached; relying on periodic scans")
                    return

    async def _inotify(self) -> None:
        self._ino = INotify()
        self._rewatch()
        loop = asyncio.get_running_loop()
        fd = self._ino.fileno()
        ev = asyncio.Event()
        loop.add_reader(fd, ev.set)
        try:
            while True:
                await ev.wait()
                ev.clear()
                if any(not e.name.startswith(".") for e in self._ino.read(timeout=0)):
                    self.trigger()
        finally:
            loop.remove_reader(fd)
