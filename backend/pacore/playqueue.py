"""User play queue (what people add from their phones). Pure Python and
synchronous so it is trivial to unit test. (The 'background' loop is optional;
scheduled programmes are handled by playback.PlaybackEngine as a separate block.)"""
from __future__ import annotations

import json
import random
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .config import get_logger

log = get_logger("queue")
MAX_ITEMS = 500
MAX_PER_USER = 20


@dataclass
class QueueItem:
    source: str            # track id
    title: str
    kind: str = "file"
    artist: str = ""
    duration: float = 0.0
    added_by: str = ""
    qid: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    start: float = 0.0     # resume offset (seconds) when a track was interrupted by a schedule

    def public(self) -> dict:
        return asdict(self)


class QueueFull(Exception):
    pass


class PlayQueue:
    def __init__(self, store: Optional[Path] = None, rng: Optional[random.Random] = None) -> None:
        self.items: list[QueueItem] = []
        self.history: list[QueueItem] = []
        self.background: list[QueueItem] = []
        self.background_name: str = ""
        self.shuffle = True
        self._bg_pos = 0
        self.store = store
        self.rng = rng or random.Random()
        self.load()

    # ---- mutations
    def add_many(self, items: list[QueueItem], play_next: bool = False) -> None:
        if len(self.items) + len(items) > MAX_ITEMS:
            raise QueueFull("queue is full")
        self.items = (items + self.items) if play_next else (self.items + items)
        self.save()

    def add(self, item: QueueItem, play_next: bool = False) -> QueueItem:
        if len(self.items) >= MAX_ITEMS:
            raise QueueFull("queue is full")
        if item.added_by and sum(1 for i in self.items if i.added_by == item.added_by) >= MAX_PER_USER:
            raise QueueFull(f"{item.added_by} already has {MAX_PER_USER} songs queued")
        if play_next:
            self.items.insert(0, item)
        else:
            self.items.append(item)
        self.save()
        return item

    def remove(self, qid: str) -> bool:
        n = len(self.items)
        self.items = [i for i in self.items if i.qid != qid]
        self.save()
        return len(self.items) != n

    def move(self, qid: str, index: int) -> bool:
        for pos, it in enumerate(self.items):
            if it.qid == qid:
                self.items.pop(pos)
                index = max(0, min(index, len(self.items)))
                self.items.insert(index, it)
                self.save()
                return True
        return False

    def clear(self) -> None:
        self.items.clear()
        self.save()

    def set_background(self, name: str, items: list[QueueItem], shuffle: bool = True) -> None:
        self.background_name, self.shuffle = name, shuffle
        self.background = list(items)
        if shuffle:
            self.rng.shuffle(self.background)
        self._bg_pos = 0
        self.save()

    def clear_background(self) -> None:
        self.set_background("", [])

    def pop_next(self) -> Optional[QueueItem]:
        """Next thing to play: user queue first, then the looping background playlist."""
        if self.items:
            it = self.items.pop(0)
        elif self.background:
            if self._bg_pos >= len(self.background):
                self._bg_pos = 0
                if self.shuffle:
                    self.rng.shuffle(self.background)
            src = self.background[self._bg_pos]
            self._bg_pos += 1
            it = QueueItem(src.source, src.title, src.kind, src.artist, src.duration, "loop")
        else:
            return None
        self.history.append(it)
        self.history = self.history[-100:]
        self.save()
        return it

    # ---- views / persistence
    def snapshot(self) -> dict:
        return {"items": [i.public() for i in self.items],
                "background": {"name": self.background_name, "count": len(self.background), "shuffle": self.shuffle},
                "history": [i.public() for i in self.history[-10:]]}

    def save(self) -> None:
        if not self.store:
            return
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store.with_suffix(".tmp")
            tmp.write_text(json.dumps({"items": [i.public() for i in self.items],
                                       "background": [i.public() for i in self.background],
                                       "background_name": self.background_name, "shuffle": self.shuffle}))
            tmp.replace(self.store)
        except OSError as e:
            log.warning("queue save failed: %s", e)

    def load(self) -> None:
        if not self.store or not self.store.exists():
            return
        try:
            d = json.loads(self.store.read_text())
            self.items = [QueueItem(**i) for i in d.get("items", [])]
            self.background = [QueueItem(**i) for i in d.get("background", [])]
            self.background_name = d.get("background_name", "")
            self.shuffle = d.get("shuffle", True)
        except Exception as e:
            log.warning("queue load failed (%s) - starting empty", e)
