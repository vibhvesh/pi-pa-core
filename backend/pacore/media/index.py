"""Media index: walks the media roots, stores tracks in SQLite, parses M3U playlists.

Roots = PA_MEDIA_DIRS (SD card folders) + every mount point under PA_MOUNT_BASE
(/media/<user>/<LABEL> when a USB stick / SD reader is auto-mounted).
Rescans are incremental: files with unchanged size+mtime are not re-tagged."""
from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..config import get_logger
from ..db import DB
from .tags import read_tags

log = get_logger("index")
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac"}
PLAYLIST_EXT = {".m3u", ".m3u8"}


def tid(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def mounts_under(base: str, mounts_file: str = "/proc/mounts") -> list[str]:
    """Mount points below `base` (USB sticks / SD readers auto-mounted by udisks)."""
    res = []
    try:
        for line in Path(mounts_file).read_text().splitlines():
            parts = line.split()
            if len(parts) > 1:
                mp = parts[1].replace("\\040", " ")
                if mp.startswith(base.rstrip("/") + "/"):
                    res.append(mp)
    except OSError:
        pass
    return sorted(res)


@dataclass
class ScanResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    total: int = 0
    playlists: int = 0
    seconds: float = 0.0


class MediaIndex:
    def __init__(self, db: DB, media_dirs: list[str], mount_base: str = "/media",
                 mounts_file: str = "/proc/mounts") -> None:
        self.db, self.media_dirs, self.mount_base, self.mounts_file = db, media_dirs, mount_base, mounts_file
        self._lock = threading.Lock()
        self.last_scan: Optional[ScanResult] = None
        self.scanning = False

    def roots(self) -> list[str]:
        roots = [d for d in self.media_dirs if d and os.path.isdir(d)]
        return roots + [m for m in mounts_under(self.mount_base, self.mounts_file) if m not in roots]

    @staticmethod
    def source_name(root: str, primary: list[str]) -> str:
        return "sd" if root in primary else os.path.basename(root.rstrip("/")) or root

    # ---------- scanning
    def scan(self) -> ScanResult:
        with self._lock:
            self.scanning = True
            t0 = time.monotonic()
            try:
                res = self._scan()
            finally:
                self.scanning = False
            res.seconds = round(time.monotonic() - t0, 2)
            res.total = self.db.q("SELECT COUNT(*) n FROM tracks")[0]["n"]
            self.last_scan = res
            log.info("scan: +%d ~%d -%d = %d tracks, %d playlists (%.1fs)", res.added, res.updated,
                     res.removed, res.total, res.playlists, res.seconds)
            return res

    def _scan(self) -> ScanResult:
        res = ScanResult()
        roots = self.roots()
        known = {r["path"]: (r["size"], r["mtime"]) for r in self.db.q("SELECT path,size,mtime FROM tracks")}
        self.db.x("UPDATE tracks SET seen=0")
        seen, upserts, m3us = [], [], []
        for root in roots:
            src = self.source_name(root, self.media_dirs)
            for dirpath, dirnames, files in os.walk(root, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith((".", "System Volume Information", "$")))
                for fn in sorted(files):
                    if fn.startswith("."):
                        continue
                    p = Path(dirpath) / fn
                    ext = p.suffix.lower()
                    if ext in PLAYLIST_EXT:
                        m3us.append((root, p))
                        continue
                    if ext not in AUDIO_EXT:
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    path = str(p)
                    seen.append((path,))
                    if known.get(path) == (st.st_size, st.st_mtime):
                        continue
                    rel_dir = os.path.relpath(dirpath, root)
                    folder = "" if rel_dir == "." else rel_dir
                    if src != "sd":
                        folder = f"{src}/{folder}".rstrip("/")
                    t = read_tags(p)
                    upserts.append((tid(path), path, root, src, folder, t["title"], t["artist"], t["album"],
                                    t["duration"], st.st_size, st.st_mtime))
                    if path in known:
                        res.updated += 1
                    else:
                        res.added += 1
        if upserts:
            self.db.many("""INSERT INTO tracks(id,path,root,source,folder,title,artist,album,duration,size,mtime,seen)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,1)
                            ON CONFLICT(path) DO UPDATE SET folder=excluded.folder,title=excluded.title,
                            artist=excluded.artist,album=excluded.album,duration=excluded.duration,
                            size=excluded.size,mtime=excluded.mtime,seen=1""", upserts)
        if seen:
            self.db.many("UPDATE tracks SET seen=1 WHERE path=?", seen)
        res.removed = self.db.x("DELETE FROM tracks WHERE seen=0")
        res.playlists = self._index_playlists(m3us)
        return res

    def _index_playlists(self, m3us: list[tuple[str, Path]]) -> int:
        self.db.x("DELETE FROM playlist_items")
        self.db.x("DELETE FROM playlists")
        n = 0
        for root, p in m3us:
            ids = []
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                target = Path(line) if os.path.isabs(line) else (p.parent / line)
                path = os.path.normpath(str(target))
                ids.append(tid(path))
            valid = {r["id"] for r in self.db.q(
                f"SELECT id FROM tracks WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else set()
            ids = [i for i in ids if i in valid]
            if not ids:
                continue
            pid = tid(str(p))
            self.db.x("INSERT OR REPLACE INTO playlists(id,name,path,root) VALUES(?,?,?,?)", (pid, p.stem, str(p), root))
            self.db.many("INSERT INTO playlist_items(playlist_id,pos,track_id) VALUES(?,?,?)",
                         [(pid, i, t) for i, t in enumerate(ids)])
            n += 1
        return n

    # ---------- queries
    @staticmethod
    def _track(r) -> dict:
        return {k: r[k] for k in ("id", "title", "artist", "album", "folder", "source", "duration")}

    def get(self, track_id: str) -> Optional[dict]:
        r = self.db.q("SELECT * FROM tracks WHERE id=?", (track_id,))
        return {**self._track(r[0]), "path": r[0]["path"]} if r else None

    def search(self, q: str = "", folder: Optional[str] = None, limit: int = 300, offset: int = 0) -> list[dict]:
        sql, args = "SELECT * FROM tracks WHERE 1=1", []
        if q:
            sql += " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? OR path LIKE ?)"
            args += [f"%{q}%"] * 4
        if folder is not None:
            sql += " AND (folder=? OR folder LIKE ?)"
            args += [folder, f"{folder}/%"]
        sql += " ORDER BY folder, title LIMIT ? OFFSET ?"
        args += [limit, offset]
        return [self._track(r) for r in self.db.q(sql, tuple(args))]

    def folders(self) -> list[dict]:
        return [{"folder": r["folder"], "count": r["n"], "duration": round(r["d"] or 0)}
                for r in self.db.q("SELECT folder, COUNT(*) n, SUM(duration) d FROM tracks GROUP BY folder ORDER BY folder")]

    def playlists(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "count": r["n"]} for r in self.db.q(
            """SELECT p.id, p.name, COUNT(i.track_id) n FROM playlists p
               LEFT JOIN playlist_items i ON i.playlist_id=p.id GROUP BY p.id ORDER BY p.name""")]

    def playlist_tracks(self, pid: str) -> list[dict]:
        return [self._track(r) for r in self.db.q(
            """SELECT t.* FROM playlist_items i JOIN tracks t ON t.id=i.track_id
               WHERE i.playlist_id=? ORDER BY i.pos""", (pid,))]

    def folder_tracks(self, folder: str) -> list[dict]:
        if folder == "*":
            return self.search(limit=100000)
        return self.search(folder=folder, limit=100000)

    def stats(self) -> dict:
        r = self.db.q("SELECT COUNT(*) n, SUM(duration) d FROM tracks")[0]
        ls = self.last_scan
        return {"tracks": r["n"], "hours": round((r["d"] or 0) / 3600, 1), "roots": self.roots(),
                "scanning": self.scanning, "last_scan": ls.__dict__ if ls else None}
