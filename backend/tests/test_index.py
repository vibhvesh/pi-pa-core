import os
import time

from pacore.db import DB
from pacore.media.index import MediaIndex, mounts_under, tid
from tests.conftest import make_wav


def idx(tmp_path, media, mounts=None):
    mf = tmp_path / "mounts"
    mf.write_text(mounts or "")
    return MediaIndex(DB(":memory:"), [str(media)], str(tmp_path / "mnt"), str(mf))


def test_scan_tags_folders_playlists(tmp_path, media):
    ix = idx(tmp_path, media)
    r = ix.scan()
    assert (r.added, r.total, r.playlists) == (4, 4, 1)
    folders = {f["folder"]: f["count"] for f in ix.folders()}
    assert folders == {"announcements": 1, "jazz": 1, "music": 2}
    t = ix.search("lemon")[0]
    assert t["title"] == "Easy Lemon" and t["duration"] == 2.0 and t["source"] == "sd"
    pl = ix.playlists()
    assert pl == [{"id": pl[0]["id"], "name": "mix", "count": 2}]          # missing file skipped
    assert [x["title"] for x in ix.playlist_tracks(pl[0]["id"])] == ["Cool Vibes", "Carefree"]
    assert len(ix.folder_tracks("music")) == 2 and len(ix.folder_tracks("*")) == 4


def test_incremental_rescan(tmp_path, media):
    ix = idx(tmp_path, media)
    ix.scan()
    r = ix.scan()
    assert (r.added, r.updated, r.removed) == (0, 0, 0)
    os.remove(media / "jazz" / "Cool_Vibes.wav")
    make_wav(media / "music" / "New_Song.wav", 1.0)
    time.sleep(0.01)
    p = media / "music" / "Carefree.wav"
    make_wav(p, 4.0)
    r = ix.scan()
    assert (r.added, r.removed, r.updated) == (1, 1, 1)
    assert ix.get(tid(str(p)))["duration"] == 4.0
    assert ix.playlist_tracks(ix.playlists()[0]["id"])[0]["title"] == "Carefree"


def test_usb_mounts_are_extra_roots(tmp_path, media):
    usb = tmp_path / "mnt" / "pi" / "MYUSB"
    make_wav(usb / "party" / "Track1.wav", 1.0)
    ix = idx(tmp_path, media, f"/dev/sda1 {usb} vfat rw 0 0\nproc /proc proc rw 0 0\n")
    assert mounts_under(str(tmp_path / "mnt"), str(tmp_path / "mounts")) == [str(usb)]
    ix.scan()
    t = ix.search("Track1")[0]
    assert t["source"] == "MYUSB" and t["folder"] == "MYUSB/party"
    (tmp_path / "mounts").write_text("")          # unplugged -> its tracks disappear
    assert ix.scan().removed == 1


def test_missing_root(tmp_path):
    ix = MediaIndex(DB(":memory:"), [str(tmp_path / "nope")], str(tmp_path / "nomnt"), str(tmp_path / "nomounts"))
    assert ix.scan().total == 0 and ix.roots() == []
