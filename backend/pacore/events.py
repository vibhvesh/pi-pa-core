"""Tiny async pub/sub hub. Modules publish state changes; the UI websocket
(/ws/events) fans them out to every connected browser."""
from __future__ import annotations

import asyncio
from typing import Any

from .config import get_logger

log = get_logger("events")


class EventHub:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, kind: str, data: Any = None) -> None:
        msg = {"type": kind, "data": data}
        for q in list(self._subs):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:  # slow client: drop oldest
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass

    @property
    def subscribers(self) -> int:
        return len(self._subs)
