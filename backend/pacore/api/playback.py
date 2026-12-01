"""Play now / queue / transport routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..playback import item_from_track
from ..playqueue import QueueFull
from .deps import is_admin, pa, require_admin

router = APIRouter(prefix="/api")


class PlayReq(BaseModel):
    target: dict                 # {"type":"tracks","ids":[..]} | {"type":"folder","folder":..} | {"type":"playlist","id":..}
    mode: str = "queue"          # now | queue
    added_by: str = ""


class VolReq(BaseModel):
    level: int


@router.post("/play")
async def play(req: PlayReq, request: Request):
    p = pa(request)
    tracks = p.resolve(req.target)
    if not tracks:
        raise HTTPException(404, "nothing to play")
    items = [item_from_track(t, req.added_by[:32]) for t in tracks]
    try:
        if req.mode == "now":
            await p.engine.play_now(items)
        else:
            await p.engine.enqueue(items)
    except QueueFull as e:
        raise HTTPException(429, str(e))
    return {"ok": True, "count": len(items), "deferred_by_ptt": p.engine.hold}


@router.get("/player")
def state(request: Request):
    return pa(request).engine.state()


@router.delete("/queue/{qid}")
def remove(qid: str, request: Request, name: str = ""):
    p = pa(request)
    it = next((i for i in p.engine.queue.items if i.qid == qid), None)
    if not it:
        raise HTTPException(404, "not in queue")
    if not is_admin(request) and (not name or it.added_by != name):
        raise HTTPException(401, "only the person who added it (or admin) can remove it")
    p.engine.queue.remove(qid)
    p.engine.publish()
    return {"ok": True}


@router.post("/queue/clear", dependencies=[Depends(require_admin)])
def clear(request: Request):
    p = pa(request)
    p.engine.queue.clear()
    p.engine.publish()
    return {"ok": True}


@router.post("/player/{action}", dependencies=[Depends(require_admin)])
async def transport(action: str, request: Request):
    e = pa(request).engine
    fn = {"skip": e.skip, "pause": e.pause, "resume": e.resume, "stop": e.stop}.get(action)
    if not fn:
        raise HTTPException(404, "unknown action")
    await fn()
    return e.state()


@router.post("/volume", dependencies=[Depends(require_admin)])
async def volume(req: VolReq, request: Request):
    await pa(request).engine.set_volume(req.level)
    return {"volume": pa(request).engine.volume}
