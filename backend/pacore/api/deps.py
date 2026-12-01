"""Shared route helpers: container access + PIN guards."""
from __future__ import annotations

from fastapi import HTTPException, Request

from ..container import PA  # noqa: F401


def pa(request: Request) -> PA:
    return request.app.state.pa


def require_admin(request: Request) -> None:
    pin = request.app.state.pa.settings.admin_pin
    if pin and (request.headers.get("x-pa-pin") or request.query_params.get("pin")) != pin:
        raise HTTPException(401, "admin PIN required")


def is_admin(request: Request) -> bool:
    pin = request.app.state.pa.settings.admin_pin
    return not pin or (request.headers.get("x-pa-pin") or request.query_params.get("pin")) == pin


def require_ptt(request: Request) -> None:
    s = request.app.state.pa.settings
    given = request.headers.get("x-pa-pin") or request.query_params.get("pin")
    allowed = {x for x in (s.ptt_pin, s.admin_pin) if x}
    if s.ptt_pin and given not in allowed:
        raise HTTPException(401, "PTT PIN required")
