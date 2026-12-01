"""Async command runner. Every module that shells out (pactl, bluetoothctl) takes
a runner so tests and mock mode can swap in fakes (see audio/fakes.py)."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Protocol

from .config import get_logger

log = get_logger("runner")


class Runner(Protocol):
    def __call__(self, cmd: list[str], timeout: float = 15, input: str | None = None) -> Awaitable[tuple[int, str]]: ...


async def run(cmd: list[str], timeout: float = 15, input: str | None = None) -> tuple[int, str]:
    try:
        p = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    try:
        out, _ = await asyncio.wait_for(p.communicate(input.encode() if input is not None else None), timeout)
    except asyncio.TimeoutError:
        p.kill()
        log.warning("timeout: %s", " ".join(cmd))
        return 124, ""
    return p.returncode or 0, out.decode(errors="replace")


RunnerFn = Callable[..., Awaitable[tuple[int, str]]]
