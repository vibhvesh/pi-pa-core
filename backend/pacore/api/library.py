"""Media index routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .deps import pa, require_admin

router = APIRouter(prefix="/api/library")


@router.get("")
def search(request: Request, q: str = "", folder: str | None = None, limit: int = 300, offset: int = 0):
    return pa(request).index.search(q, folder, min(limit, 1000), offset)


@router.get("/folders")
def folders(request: Request):
    return pa(request).index.folders()


@router.get("/playlists")
def playlists(request: Request):
    return pa(request).index.playlists()


@router.get("/playlists/{pid}")
def playlist(pid: str, request: Request):
    tracks = pa(request).index.playlist_tracks(pid)
    if not tracks:
        raise HTTPException(404, "no such playlist")
    return tracks


@router.get("/stats")
def stats(request: Request):
    return pa(request).index.stats()


@router.post("/rescan", dependencies=[Depends(require_admin)])
async def rescan(request: Request):
    return (await pa(request).watcher.rescan()).__dict__
