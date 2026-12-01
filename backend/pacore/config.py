"""All settings come from environment variables (systemd loads /etc/pi-pa-core/pa.env)."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # media: SD-card folder(s) + auto-mounted USB/SD readers (each mount under /media is its own root)
    media_dirs: list[str] = field(default_factory=lambda: _env("PA_MEDIA_DIRS", "/home/pi/media").split(":"))
    mount_base: str = field(default_factory=lambda: _env("PA_MOUNT_BASE", "/media"))
    rescan_minutes: int = field(default_factory=lambda: _int("PA_RESCAN_MIN", 15))
    use_inotify: bool = field(default_factory=lambda: _bool("PA_INOTIFY", True))
    data_dir: Path = field(default_factory=lambda: Path(_env("PA_DATA_DIR", "/var/lib/pi-pa-core")))
    run_dir: Path = field(default_factory=lambda: Path(_env("PA_RUN_DIR", "/run/pi-pa-core")))
    web_dir: Path = field(default_factory=lambda: Path(_env("PA_WEB_DIR", str(Path(__file__).resolve().parents[2] / "web"))))
    # audio
    mock_audio: bool = field(default_factory=lambda: _bool("PA_MOCK_AUDIO", False))
    default_output: str = field(default_factory=lambda: _env("PA_DEFAULT_OUTPUT", "auto"))  # auto|usb|bluetooth|jack|hdmi|<sink>
    music_volume: int = field(default_factory=lambda: _int("PA_MUSIC_VOLUME", 80))
    duck_mode: str = field(default_factory=lambda: _env("PA_DUCK_MODE", "pause"))  # pause | duck
    duck_volume: int = field(default_factory=lambda: _int("PA_DUCK_VOLUME", 15))
    chime: bool = field(default_factory=lambda: _bool("PA_CHIME", True))
    voice_rate: int = field(default_factory=lambda: _int("PA_VOICE_RATE", 12000))
    max_talk_seconds: int = field(default_factory=lambda: _int("PA_MAX_TALK_S", 120))
    bt_reconnect_s: int = field(default_factory=lambda: _int("PA_BT_RECONNECT_S", 20))
    # web / security
    http_port: int = field(default_factory=lambda: _int("PA_HTTP_PORT", 80))
    https_port: int = field(default_factory=lambda: _int("PA_HTTPS_PORT", 443))
    tls_cert: str = field(default_factory=lambda: _env("PA_TLS_CERT", "/etc/pi-pa-core/tls/pa.crt"))
    tls_key: str = field(default_factory=lambda: _env("PA_TLS_KEY", "/etc/pi-pa-core/tls/pa.key"))
    admin_pin: str = field(default_factory=lambda: _env("PA_ADMIN_PIN", ""))
    ptt_pin: str = field(default_factory=lambda: _env("PA_PTT_PIN", ""))
    portal_ip: str = field(default_factory=lambda: _env("PA_PORTAL_IP", "10.42.0.1"))
    log_level: str = field(default_factory=lambda: _env("PA_LOG_LEVEL", "INFO"))

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.run_dir):
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                logging.getLogger("pa").warning("cannot create %s", p)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"pa.{name}")


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
