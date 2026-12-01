import asyncio
from datetime import datetime

import pytest

from pacore.db import DB
from pacore.scheduler import Entry, Scheduler, due_entries, next_run

MON = datetime(2026, 11, 30, 8, 59, 50)  # Monday
T = {"type": "folder", "folder": "music"}


def E(**kw):
    return Entry(kw.pop("name", "x"), kw.pop("time", "09:00"), kw.pop("target", T), **kw)


@pytest.mark.parametrize("repeat,day,expect", [
    ("daily", MON, True), ("weekdays", MON, True), ("weekends", MON, False),
    ("weekends", datetime(2026, 12, 5, 8, 59, 50), True), ("weekdays", datetime(2026, 12, 6, 8, 59, 50), False)])
def test_repeat_modes(repeat, day, expect):
    e = E(repeat=repeat)
    assert bool(due_entries([e], day, day.replace(hour=9, minute=0, second=5))) is expect


def test_custom_once_and_window():
    custom = E(repeat="custom", days=[0, 2])
    once = E(repeat="once", date="2026-11-30")
    later = E(time="09:30")
    got = due_entries([later, custom, once], MON, MON.replace(hour=9, minute=1))
    assert got == [custom, once]
    assert due_entries([custom], MON.replace(hour=9, minute=1), MON.replace(hour=9, minute=2)) == []


def test_clock_jumps():
    e = E()
    assert due_entries([e], datetime(2026, 11, 29, 9, 0), MON.replace(hour=12)) == []   # clamp
    assert due_entries([e], MON.replace(hour=10), MON) == []                            # backwards


@pytest.mark.parametrize("bad", [
    dict(time="9:00"), dict(repeat="hourly"), dict(repeat="custom", days=[]), dict(repeat="once"),
    dict(target={"type": "tracks", "ids": []}), dict(target={"type": "song"}), dict(volume=150), dict(name=" ")])
def test_validation(bad):
    with pytest.raises(ValueError):
        E(**bad).validate()


def test_next_run():
    assert next_run(E(repeat="weekends"), MON) == datetime(2026, 12, 5, 9, 0)
    assert next_run(E(repeat="once", date="2027-01-01"), MON) == datetime(2027, 1, 1, 9, 0)


def test_scheduler_fires_persists_and_once_disables(tmp_path):
    clock = {"now": MON}
    fired = []

    async def handler(e):
        fired.append(e.name)
        return "started"

    db = DB(tmp_path / "s.db")
    s = Scheduler(db, handler, clock=lambda: clock["now"])
    s.add(E(name="daily"))
    s.add(E(name="once", repeat="once", date="2026-11-30", volume=40))
    clock["now"] = MON.replace(hour=9, minute=0, second=30)
    asyncio.run(s.run_due())
    assert sorted(fired) == ["daily", "once"] and s.history[-1]["status"] == "started"
    s2 = Scheduler(DB(tmp_path / "s.db"), handler, clock=lambda: clock["now"])
    assert {e.name: e.enabled for e in s2.entries} == {"daily": True, "once": False}
    eid = s2.entries[0].id
    assert s2.update(eid, {"time": "10:15"}).time == "10:15"
    assert s2.delete(eid) and not s2.delete("zz")
    assert len(Scheduler(DB(tmp_path / "s.db"), handler).entries) == 1
