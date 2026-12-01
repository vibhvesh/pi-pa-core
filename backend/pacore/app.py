"""FastAPI application factory."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import library, outputs, playback, schedule, system, ws
from .config import Settings, setup_logging
from .container import PA, build


def create_app(settings: Optional[Settings] = None, pa: Optional[PA] = None) -> FastAPI:
    s = settings or Settings()
    setup_logging(s.log_level)
    container = pa or build(s)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await container.start()
        yield
        await container.stop()

    app = FastAPI(title="Pi PA core", lifespan=lifespan)
    app.state.pa = container
    for r in (library.router, playback.router, schedule.router, outputs.router, system.router, ws.router):
        app.include_router(r)
    if s.web_dir.is_dir():
        app.mount("/static", StaticFiles(directory=s.web_dir), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(s.web_dir / "index.html")
    return app
