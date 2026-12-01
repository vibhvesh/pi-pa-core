"""Schedule CRUD routes."""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..scheduler import Entry
from .deps import pa, require_admin

router = APIRouter(prefix="/api/schedule")


class EntryIn(BaseModel):
    name: str
    time: str
    target: dict
    repeat: str = "daily"
    days: list[int] = Field(default_factory=list)
    date: str | None = None
    volume: int | None = None
    shuffle: bool = False
    enabled: bool = True


@router.get("")
def listing(request: Request):
    s = pa(request).scheduler
    return {"entries": s.listing(), "history": s.history[-15:]}


@router.post("", dependencies=[Depends(require_admin)])
def create(e: EntryIn, request: Request):
    try:
        return asdict(pa(request).scheduler.add(Entry(**e.model_dump())))
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@router.put("/{eid}", dependencies=[Depends(require_admin)])
def update(eid: str, e: EntryIn, request: Request):
    try:
        return asdict(pa(request).scheduler.update(eid, e.model_dump()))
    except KeyError:
        raise HTTPException(404, "no such entry")
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@router.delete("/{eid}", dependencies=[Depends(require_admin)])
def delete(eid: str, request: Request):
    if not pa(request).scheduler.delete(eid):
        raise HTTPException(404, "no such entry")
    return {"ok": True}


@router.post("/{eid}/run", dependencies=[Depends(require_admin)])
async def run_now(eid: str, request: Request):
    s = pa(request).scheduler
    e = next((x for x in s.entries if x.id == eid), None)
    if not e:
        raise HTTPException(404, "no such entry")
    return {"status": await s.fire(e)}
