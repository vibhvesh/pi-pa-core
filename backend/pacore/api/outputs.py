"""Audio output + Bluetooth speaker routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .deps import pa, require_admin

router = APIRouter(prefix="/api")


class PrefReq(BaseModel):
    preference: str  # auto | usb | bluetooth | jack | hdmi | <sink name>


@router.get("/outputs")
async def outputs(request: Request):
    o = pa(request).outputs
    await o.detect()
    return o.state()


@router.post("/outputs", dependencies=[Depends(require_admin)])
async def set_output(req: PrefReq, request: Request):
    p = pa(request)
    await p.outputs.set_preference(req.preference)
    p.db.set("output_preference", p.outputs.preference)
    return p.outputs.state()


@router.post("/outputs/test", dependencies=[Depends(require_admin)])
async def test_tone(request: Request):
    """Plays the chime on the current output (through the PTT path, so it respects priority)."""
    a = pa(request).arbiter
    if not await a.acquire("test-tone", "🔔 test", "system"):
        raise HTTPException(409, "someone is talking")
    await a.release("test-tone", "test")
    return {"ok": True}


@router.get("/bluetooth")
async def bt_state(request: Request):
    return await pa(request).bluetooth.state()


@router.post("/bluetooth/scan", dependencies=[Depends(require_admin)])
async def bt_scan(request: Request, seconds: int = 8):
    return await pa(request).bluetooth.scan(max(3, min(seconds, 20)))


@router.post("/bluetooth/{mac}/{action}", dependencies=[Depends(require_admin)])
async def bt_action(mac: str, action: str, request: Request):
    p = pa(request)
    bt = p.bluetooth
    try:
        if action == "connect":
            res = await bt.connect(mac)
            if res["connected"] and p.outputs.preference in ("auto", "bluetooth"):
                await p.outputs.apply()
            return res
        if action == "disconnect":
            await bt.disconnect(mac)
        elif action == "forget":
            await bt.forget(mac)
        else:
            raise HTTPException(404, "unknown action")
    except ValueError as e:
        raise HTTPException(400, str(e))
    await p.outputs.apply()
    return {"ok": True}
