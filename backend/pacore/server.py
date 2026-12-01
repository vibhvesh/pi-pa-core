"""Entry point: serves the same app on HTTP (port 80, http://pa.local)
and HTTPS (port 443, needed because browsers only allow microphone access on
secure origins). Usage:  python -m pacore.server"""
from __future__ import annotations

import asyncio
import os

import uvicorn

from .app import create_app
from .config import Settings, get_logger

log = get_logger("server")


async def main() -> None:
    s = Settings()
    app = create_app(s)
    servers = [uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=s.http_port, log_level="warning",
                                             lifespan="on", ws_max_size=1 << 20))]
    if os.path.exists(s.tls_cert) and os.path.exists(s.tls_key) and s.https_port:
        servers.append(uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=s.https_port, log_level="warning",
                                                     lifespan="off", ssl_certfile=s.tls_cert,
                                                     ssl_keyfile=s.tls_key, ws_max_size=1 << 20)))
    else:
        log.warning("TLS cert not found (%s) - HTTPS disabled; browser mic needs https", s.tls_cert)
    log.info("serving http:%s%s", s.http_port, f" https:{s.https_port}" if len(servers) > 1 else "")
    await asyncio.gather(*(srv.serve() for srv in servers))


if __name__ == "__main__":
    asyncio.run(main())
