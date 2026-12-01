"""Scheduler: play SD-card audio at set times.

Entry = what (tracks | folder | playlist) + when (HH:MM) + repeat
(daily | weekdays | weekends | custom days | once on a date) + optional volume.
`due_entries()` is a pure function so the timing logic is easy to unit test.
Entries are stored in SQLite (schedules table)."""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, Optional

from .config import get_logger
from .db import DB

log = get_logger("scheduler")
REPEATS = ("daily", "weekdays", "weekends", "custom", "once")
TARGETS = ("tracks", "folder", "playlist")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MAX_CATCHUP = timedelta(minutes=5)  # after a clock jump/boot, don't replay older entries


@dataclass
class Entry:
    name: str
    time: str                                    # "HH:MM" Pi local time
    target: dict                                 # {"type":"tracks","ids":[..]} | {"type":"folder","folder":".."} | {"type":"playlist","id":".."}
    repeat: str = "daily"
    days: list[int] = field(default_factory=list)  # custom: 0=Mon .. 6=Sun
    date: Optional[str] = None                   # once: "YYYY-MM-DD"
    volume: Optional[int] = None                 # 0-100, None = keep current
    shuffle: bool = False
    enabled: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("name required")
        if not TIME_RE.match(self.time):
            raise ValueError("time must be HH:MM (24h)")
        if self.repeat not in REPEATS:
            raise ValueError(f"repeat must be one of {REPEATS}")
        if self.repeat == "custom" and (not self.days or any(d not in range(7) for d in self.days)):
            raise ValueError("custom repeat needs days 0 (Mon) .. 6 (Sun)")
        if self.repeat == "once":
            if not self.date:
                raise ValueError("'once' needs a date")
            date.fromisoformat(self.date)
        t = self.target or {}
        if t.get("type") not in TARGETS:
            raise ValueError(f"target.type must be one of {TARGETS}")
        if t["type"] == "tracks" and not t.get("ids"):
            raise ValueError("pick at least one track")
        if t["type"] == "folder" and "folder" not in t:
            raise ValueError("target.folder required")
        if t["type"] == "playlist" and not t.get("id"):
            raise ValueError("target.id required")
        if self.volume is not None and not 0 <= int(self.volume) <= 100:
            raise ValueError("volume 0-100")

    def runs_on(self, d: date) -> bool:
        wd = d.weekday()
        return {"daily": True, "weekdays": wd < 5, "weekends": wd >= 5,
                "custom": wd in self.days, "once": d.isoformat() == self.date}[self.repeat]

    def fire_times(self, start: datetime, end: datetime) -> list[datetime]:
        hh, mm = map(int, self.time.split(":"))
        out, d = [], start.date()
        while d <= end.date():
            dt = datetime.combine(d, datetime.min.time()).replace(hour=hh, minute=mm)
            if self.runs_on(d) and start < dt <= end:
                out.append(dt)
            d += timedelta(days=1)
        return out


def due_entries(entries: list[Entry], prev: datetime, now: datetime) -> list[Entry]:
    """Enabled entries whose time falls in (prev, now], oldest first. Clamps big gaps."""
    if now <= prev:
        return []
    if now - prev > MAX_CATCHUP:
        prev = now - MAX_CATCHUP
    hits = []
    for e in entries:
        if e.enabled:
            ft = e.fire_times(prev, now)
            if ft:
                hits.append((ft[0], e))
    return [e for _, e in sorted(hits, key=lambda x: x[0])]


def next_run(e: Entry, now: datetime) -> Optional[datetime]:
    if not e.enabled:
        return None
    t = e.fire_times(now, now + timedelta(days=8 if e.repeat != "once" else 3700))
    return t[0] if t else None


Handler = Callable[[Entry], Awaitable[str]]


class Scheduler:
    def __init__(self, db: Optional[DB], handler: Handler, clock: Callable[[], datetime] = datetime.now,
                 tick: float = 5.0) -> None:
        self.db, self.handler, self.clock, self.tick = db, handler, clock, tick
        self.entries: list[Entry] = []
        self.history: list[dict] = []
        self._task: Optional[asyncio.Task] = None
        self._prev = clock()
        self.load()

    def _find(self, eid: str) -> Entry:
        for e in self.entries:
            if e.id == eid:
                return e
        raise KeyError(eid)

    def add(self, e: Entry) -> Entry:
        e.validate()
        self.entries.append(e)
        self._save(e)
        return e

    def update(self, eid: str, data: dict) -> Entry:
        old = self._find(eid)
        new = Entry(**{**asdict(old), **data, "id": eid})
        new.validate()
        self.entries[self.entries.index(old)] = new
        self._save(new)
        return new

    def delete(self, eid: str) -> bool:
        try:
            self.entries.remove(self._find(eid))
        except KeyError:
            return False
        if self.db:
            self.db.x("DELETE FROM schedules WHERE id=?", (eid,))
        return True

    def listing(self) -> list[dict]:
        now = self.clock()
        out = []
        for e in sorted(self.entries, key=lambda x: x.time):
            nr = next_run(e, now)
            out.append({**asdict(e), "next_run": nr.isoformat(timespec="minutes") if nr else None})
        return out

    def start(self) -> None:
        self._prev = self.clock()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.tick)
            try:
                await self.run_due()
            except Exception:
                log.exception("scheduler tick")

    async def run_due(self) -> list[Entry]:
        now = self.clock()
        fired = due_entries(self.entries, self._prev, now)
        self._prev = max(self._prev, now)
        for e in fired:
            await self.fire(e)
            if e.repeat == "once":
                e.enabled = False
                self._save(e)
        return fired

    async def fire(self, e: Entry) -> str:
        log.info("schedule fire: %s", e.name)
        try:
            status = await self.handler(e)
        except Exception as ex:
            status = f"error: {ex}"
            log.exception("schedule %s failed", e.name)
        self.history = (self.history + [{"id": e.id, "name": e.name, "status": status,
                                         "at": self.clock().isoformat(timespec="seconds")}])[-30:]
        return status

    def _save(self, e: Entry) -> None:
        if self.db:
            self.db.x("INSERT OR REPLACE INTO schedules(id,data) VALUES(?,?)", (e.id, json.dumps(asdict(e))))

    def load(self) -> None:
        if not self.db:
            return
        for r in self.db.q("SELECT data FROM schedules"):
            try:
                self.entries.append(Entry(**json.loads(r["data"])))
            except Exception as ex:
                log.warning("bad schedule row skipped: %s", ex)
