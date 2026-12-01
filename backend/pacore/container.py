"""Builds and wires every component once. Routes reach it via request.app.state.pa."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional

from .audio.arbiter import PriorityArbiter
from .audio.bluetooth import BluetoothManager
from .audio.fakes import FakeSystem
from .audio.outputs import OutputManager
from .audio.player import BasePlayer, make_player
from .audio.voice import BaseVoiceOut, make_voice_out
from .config import Settings, get_logger
from .db import DB
from .events import EventHub
from .media.index import MediaIndex
from .media.watcher import MediaWatcher
from .playback import Block, PlaybackEngine, item_from_track
from .playqueue import PlayQueue
from .runner import run
from .scheduler import Entry, Scheduler

log = get_logger("container")


@dataclass
class PA:
    settings: Settings
    db: DB
    events: EventHub
    index: MediaIndex
    watcher: MediaWatcher
    player: BasePlayer
    voice: BaseVoiceOut
    arbiter: PriorityArbiter
    engine: PlaybackEngine
    outputs: OutputManager
    bluetooth: BluetoothManager
    scheduler: Scheduler = field(init=False)
    fake: Optional[FakeSystem] = None

    def resolve(self, target: dict) -> list[dict]:
        """tracks | folder | playlist -> list of track dicts (index order)."""
        t = target.get("type")
        if t == "tracks":
            return [x for x in (self.index.get(i) for i in target.get("ids", [])) if x]
        if t == "folder":
            return self.index.folder_tracks(target.get("folder", ""))
        if t == "playlist":
            return self.index.playlist_tracks(target.get("id", ""))
        return []

    async def fire_schedule(self, e: Entry) -> str:
        tracks = self.resolve(e.target)
        if not tracks:
            raise RuntimeError("nothing to play (files missing?)")
        if e.shuffle:
            random.shuffle(tracks)
        block = Block(e.name, [item_from_track(t, "schedule") for t in tracks], e.volume, e.id)
        return await self.engine.start_block(block)

    async def start(self) -> None:
        self.settings.ensure_dirs()
        await self.watcher.rescan()
        await self.player.start()
        await self.player.set_volume(self.settings.music_volume)
        self.arbiter.start()
        self.scheduler.start()
        self.watcher.start()
        await self.outputs.apply()
        self.outputs.start()
        self.bluetooth.start()
        log.info("PA core ready (mock_audio=%s, %d tracks)", self.settings.mock_audio,
                 self.index.stats()["tracks"])

    async def stop(self) -> None:
        for c in (self.scheduler, self.watcher, self.outputs, self.bluetooth, self.arbiter):
            await c.stop()
        await self.player.close()


def build(settings: Optional[Settings] = None) -> PA:
    s = settings or Settings()
    db = DB(s.data_dir / "pa.db")
    events = EventHub()
    index = MediaIndex(db, s.media_dirs, s.mount_base)
    fake = FakeSystem() if s.mock_audio else None
    runner = fake or run
    player = make_player(s)
    voice = make_voice_out(s)
    arbiter = PriorityArbiter(voice, s, events)
    engine = PlaybackEngine(player, PlayQueue(s.data_dir / "queue.json"), index, arbiter, events, s)
    outputs = OutputManager(db.get("output_preference", s.default_output), runner,
                            on_change=lambda: events.publish("outputs", outputs.state()))
    bt = BluetoothManager(runner, get_saved=lambda: db.get("bt_device"), save=lambda m: db.set("bt_device", m),
                          on_change=lambda: events.publish("bluetooth", None), reconnect_s=s.bt_reconnect_s)
    watcher = MediaWatcher(index, s.rescan_minutes, s.use_inotify,
                           on_change=lambda: events.publish("library", index.stats()))
    pa = PA(s, db, events, index, watcher, player, voice, arbiter, engine, outputs, bt, fake=fake)
    pa.scheduler = Scheduler(db, pa.fire_schedule)
    return pa
