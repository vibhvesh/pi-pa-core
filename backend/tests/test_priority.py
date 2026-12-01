"""PTT always wins: pause/duck, one talker, schedules deferred during PTT, music resumes."""
import asyncio

import pytest

from pacore.audio import arbiter as arb_mod
from pacore.audio.arbiter import PriorityArbiter
from pacore.audio.player import MockPlayer
from pacore.audio.voice import MockVoiceOut
from pacore.config import Settings
from pacore.db import DB
from pacore.events import EventHub
from pacore.media.index import MediaIndex
from pacore.playback import Block, PlaybackEngine, item_from_track
from pacore.playqueue import PlayQueue


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(arb_mod, "TAIL_S", 0.05)


def rig(tmp_path, media, duck_mode="pause"):
    s = Settings()
    s.duck_mode = duck_mode
    ix = MediaIndex(DB(":memory:"), [str(media)], str(tmp_path / "nomnt"), str(tmp_path / "nomounts"))
    ix.scan()
    p = MockPlayer(default_seconds=60)
    p.volume = s.music_volume
    v = MockVoiceOut(s.voice_rate)
    a = PriorityArbiter(v, s, EventHub())
    e = PlaybackEngine(p, PlayQueue(), ix, a, EventHub(), s)
    return s, ix, p, v, a, e


def items(ix, folder):
    return [item_from_track(t) for t in ix.folder_tracks(folder)]


def run(coro):
    return asyncio.run(coro)


def test_ptt_pauses_music_and_resumes(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        await e.enqueue(items(ix, "music"))
        assert p.playing and not p.paused
        assert await a.acquire("u1", "Ravi")
        assert p.paused and e.hold and v.last_session_bytes > 0        # chime played
        assert not await a.acquire("u2", "Asha")                        # one talker at a time
        await a.feed("u1", b"\x00\x01" * 240)
        await a.release("u1")
        await asyncio.sleep(0.2)
        assert not p.paused and not e.hold
        assert a.log[-1]["name"] == "Ravi"
    run(go())


def test_duck_mode_lowers_then_restores(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media, "duck")
        await e.enqueue(items(ix, "music"))
        await a.acquire("u1", "Ravi")
        assert not p.paused and p.volume == s.duck_volume
        await e.skip()                                     # track change while ducked stays ducked
        assert p.volume == s.duck_volume
        await a.release("u1")
        await asyncio.sleep(1.0)
        assert p.volume == s.music_volume
    run(go())


def test_schedule_during_ptt_waits_then_plays_then_music_resumes(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        await e.enqueue(items(ix, "music"))
        song = e.current.title
        await asyncio.sleep(0.3)
        await a.acquire("u1", "Ravi")
        r = await e.start_block(Block("Jazz hour", items(ix, "jazz"), volume=40))
        assert r == "deferred" and p.paused and e.current.title == song   # nothing starts over PTT
        await a.release("u1")
        await asyncio.sleep(0.2)
        assert e.layer == "schedule" and e.current.title == "Cool Vibes" and p.volume == 40
        assert e.queue.items[0].title == song and e.queue.items[0].start >= 0   # interrupted song re-queued
        await p._emit_end("eof")                       # jazz block finishes
        assert e.layer == "queue" and e.current.title == song and p.volume == s.music_volume
        assert p.last_start == e.current.start          # resumes from where it was
    run(go())


def test_schedule_without_ptt_interrupts_queue_and_play_now_overrides(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        await e.enqueue(items(ix, "music"))
        assert await e.start_block(Block("Ann", items(ix, "announcements"))) == "started"
        assert e.layer == "schedule" and e.current.title == "01 ding dong"
        await e.play_now(items(ix, "jazz"))
        assert e.layer == "queue" and e.current.title == "Cool Vibes" and e.block is None
    run(go())


def test_play_now_during_ptt_waits(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        await a.acquire("u1", "Ravi")
        await e.play_now(items(ix, "jazz"))
        assert e.current is None and not p.playing           # held
        await a.release("u1")
        await asyncio.sleep(0.2)
        assert e.current.title == "Cool Vibes" and p.playing
    run(go())


def test_back_to_back_talkers_keep_music_paused(env, tmp_path, media):
    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        await e.enqueue(items(ix, "music"))
        await a.acquire("u1", "Ravi")
        await a.release("u1")
        await a.acquire("u2", "Asha")                        # within the tail
        await asyncio.sleep(0.2)
        assert p.paused and e.hold
        await a.release("u2")
        await asyncio.sleep(0.2)
        assert not p.paused
    run(go())


def test_silence_timeout_releases(env, tmp_path, media, monkeypatch):
    monkeypatch.setattr(arb_mod, "SILENCE_TIMEOUT_S", 0.3)

    async def go():
        s, ix, p, v, a, e = rig(tmp_path, media)
        a.start()
        await a.acquire("u1", "Ravi")
        await asyncio.sleep(1.2)
        assert a.talker is None and a.log[-1]["reason"] == "silence"
        await a.stop()
    run(go())
