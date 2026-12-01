"""PlaybackEngine: what plays, in which order, and how PTT interrupts it.

Layers (highest first):
  1. PTT (arbiter)        - music is paused (or ducked) while anyone talks
  2. scheduled block      - tracks from a schedule entry, optional volume
  3. user queue           - songs people added from their phones
A schedule that fires during PTT is deferred and starts right after the talk.
A schedule that interrupts a queue song re-queues that song at its position."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional

from .audio.arbiter import PriorityArbiter
from .audio.player import BasePlayer
from .config import Settings, get_logger
from .events import EventHub
from .media.index import MediaIndex
from .playqueue import PlayQueue, QueueItem

log = get_logger("playback")
RESUME_BACKOFF_S = 2.0  # restart interrupted songs slightly earlier


@dataclass
class Block:
    name: str
    items: list[QueueItem]
    volume: Optional[int] = None
    entry_id: str = ""
    total: int = field(init=False)

    def __post_init__(self) -> None:
        self.total = len(self.items)


def item_from_track(t: dict, added_by: str = "") -> QueueItem:
    return QueueItem(t["id"], t["title"], "file", t.get("artist", ""), t.get("duration", 0.0), added_by)


class PlaybackEngine:
    def __init__(self, player: BasePlayer, queue: PlayQueue, index: MediaIndex, arbiter: PriorityArbiter,
                 events: EventHub, settings: Settings) -> None:
        self.player, self.queue, self.index, self.arbiter = player, queue, index, arbiter
        self.events, self.s = events, settings
        self.volume = settings.music_volume
        self.current: Optional[QueueItem] = None
        self.layer: Optional[str] = None       # 'schedule' | 'queue'
        self.block: Optional[Block] = None
        self.deferred: list[Block] = []
        self.stopped = True
        self.hold = False                      # PTT in progress
        self._paused_by_ptt = False
        self._pending_next = False
        self._lock = asyncio.Lock()
        player.on_end = self._on_end
        arbiter.on_ptt_start = self.ptt_start
        arbiter.on_ptt_end = self.ptt_end

    # ---------- volume
    def effective_volume(self) -> int:
        if self.layer == "schedule" and self.block and self.block.volume is not None:
            return self.block.volume
        return self.volume

    async def _apply_volume(self) -> None:
        if self.hold and self.s.duck_mode == "duck":
            await self.player.set_volume(min(self.s.duck_volume, self.effective_volume()))
        else:
            await self.player.set_volume(self.effective_volume())

    async def set_volume(self, v: int) -> None:
        self.volume = max(0, min(100, int(v)))
        if not self.hold:
            await self._apply_volume()
        self.publish()

    # ---------- PTT hooks (called by the arbiter)
    async def ptt_start(self) -> None:
        self.hold = True
        if self.player.playing and not self.player.paused:
            if self.s.duck_mode == "pause":
                await self.player.pause()
                self._paused_by_ptt = True
            else:
                await self.player.fade_to(min(self.s.duck_volume, self.effective_volume()), ms=250)
        self.publish()

    async def ptt_end(self) -> None:
        self.hold = False
        if self.deferred:
            blocks, self.deferred = self.deferred, []
            for b in blocks:  # several schedules fired during one long talk: play them in order
                await self.start_block(b, merge=b is not blocks[0])
        elif self._pending_next:
            self._pending_next = False
            await self.play_next()
        elif self._paused_by_ptt:
            await self.player.resume()
        if self._paused_by_ptt:
            self._paused_by_ptt = False
        if self.player.playing:
            await self.player.fade_to(self.effective_volume(), ms=600)
        self.publish()

    # ---------- core
    async def _on_end(self, reason: str) -> None:
        if reason == "error":
            log.warning("cannot play %s - skipping", self.current and self.current.title)
        self.current = None
        if not self.stopped:
            await self.play_next()
        else:
            self.publish()

    async def play_next(self) -> Optional[QueueItem]:
        if self.hold and self.s.duck_mode == "pause":
            self._pending_next = True  # never start music over a live talker
            self.publish()
            return None
        async with self._lock:
            for _ in range(100):
                if self.block and self.block.items:
                    it, layer = self.block.items.pop(0), "schedule"
                else:
                    if self.block is not None:
                        log.info("schedule '%s' finished", self.block.name)
                        self.block = None
                    it, layer = self.queue.pop_next(), "queue"
                if not it:
                    self.current, self.layer, self.stopped = None, None, True
                    await self.player.stop()
                    self.publish()
                    return None
                t = self.index.get(it.source)
                if not t:
                    continue  # file vanished (USB unplugged): skip
                self.current, self.layer, self.stopped = it, layer, False
                await self.player.play(t["path"], t.get("duration") or None, start=it.start)
                await self._apply_volume()
                self.publish()
                return it
            return None

    async def start_block(self, block: Block, merge: bool = False) -> str:
        """Called when a schedule fires. Returns 'deferred' | 'started'."""
        if self.hold or self.arbiter.busy:
            self.deferred.append(block)
            log.info("schedule '%s' deferred until PTT ends", block.name)
            self.publish()
            return "deferred"
        if merge and self.block:
            self.block.items.extend(block.items)
            return "started"
        if self.current and self.layer == "queue":
            pos = await self.player.position() or 0.0
            cur = self.current
            back = QueueItem(cur.source, cur.title, cur.kind, cur.artist, cur.duration, cur.added_by,
                             start=max(0.0, pos - RESUME_BACKOFF_S))
            self.queue.add(back, play_next=True)  # resume it after the scheduled block
        self.block = block
        log.info("schedule '%s' starts (%d tracks)", block.name, block.total)
        await self.play_next()
        return "started"

    # ---------- user actions
    async def play_now(self, items: list[QueueItem]) -> None:
        self.queue.add_many(items, play_next=True)
        self.block = None  # explicit user choice overrides the running schedule block
        await self.play_next()

    async def enqueue(self, items: list[QueueItem]) -> None:
        self.queue.add_many(items)
        if self.current is None and not self.hold:
            await self.play_next()
        self.publish()

    async def skip(self) -> None:
        await self.play_next()

    async def pause(self) -> None:
        await self.player.pause()
        self.publish()

    async def resume(self) -> None:
        if self.current is None:
            await self.play_next()
        elif not self.hold:
            await self.player.resume()
        self.publish()

    async def stop(self) -> None:
        self.stopped, self.current, self.layer, self.block = True, None, None, None
        self._pending_next = False
        await self.player.stop()
        self.publish()

    def state(self) -> dict:
        b = self.block
        return {"current": self.current.public() if self.current else None, "layer": self.layer,
                "paused": self.player.paused, "stopped": self.stopped, "volume": self.volume,
                "effective_volume": self.effective_volume(), "ptt_hold": self.hold,
                "schedule_block": {"name": b.name, "left": len(b.items), "total": b.total,
                                   "volume": b.volume} if b else None,
                "deferred": [d.name for d in self.deferred],
                "queue": self.queue.snapshot()}

    def publish(self) -> None:
        self.events.publish("player", self.state())
