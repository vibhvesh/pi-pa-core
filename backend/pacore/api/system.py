"""Overall state + health."""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import __version__
from .deps import is_admin, pa

router = APIRouter()


@router.get("/api/state")
def state(request: Request):
    p = pa(request)
    return {"version": __version__, "player": p.engine.state(), "floor": p.arbiter.state(),
            "outputs": p.outputs.state(), "library": p.index.stats(), "mock_audio": p.settings.mock_audio,
            "admin": is_admin(request), "duck_mode": p.settings.duck_mode,
            "pins": {"admin": bool(p.settings.admin_pin), "ptt": bool(p.settings.ptt_pin)},
            "portal": {"ip": p.settings.portal_ip, "https_port": p.settings.https_port}}


@router.get("/api/health")
def health():
    return {"ok": True}
