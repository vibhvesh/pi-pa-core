"""WebSocket endpoints: /ws/ptt (live voice in) and /ws/events (UI state push)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..ptt import PttSession

router = APIRouter()


@router.websocket("/ws/ptt")
async def ws_ptt(ws: WebSocket):
    await ws.accept()
    p = ws.app.state.pa

    async def send(msg: dict) -> None:
        try:
            await ws.send_json(msg)
        except Exception:
            pass

    sess = PttSession(p.arbiter, p.settings, send)
    events = p.events.subscribe()

    async def pump_floor():
        while True:
            m = await events.get()
            if m["type"] == "floor":
                await send({"t": "floor", "floor": m["data"]["talker"]})

    pump = asyncio.create_task(pump_floor())
    try:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                break
            if m.get("bytes") is not None:
                await sess.on_binary(m["bytes"])
            elif m.get("text") is not None:
                await sess.on_text(m["text"])
    except WebSocketDisconnect:
        pass
    finally:
        pump.cancel()
        p.events.unsubscribe(events)
        await sess.close()


@router.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    await ws.accept()
    p = ws.app.state.pa
    q = p.events.subscribe()
    try:
        await ws.send_json({"type": "player", "data": p.engine.state()})
        await ws.send_json({"type": "floor", "data": p.arbiter.state()})
        await ws.send_json({"type": "outputs", "data": p.outputs.state()})
        while True:
            getter = asyncio.create_task(q.get())
            recv = asyncio.create_task(ws.receive())
            done, _ = await asyncio.wait({getter, recv}, return_when=asyncio.FIRST_COMPLETED)
            if recv in done:
                getter.cancel()
                if recv.result()["type"] == "websocket.disconnect":
                    break
                continue
            recv.cancel()
            await ws.send_json(getter.result())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        p.events.unsubscribe(q)
