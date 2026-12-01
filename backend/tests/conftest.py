import struct
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def make_wav(p: Path, seconds: float = 1.0, rate: int = 8000) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(p), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))


@pytest.fixture
def media(tmp_path):
    """SD-card style library: folders + an M3U playlist (relative paths, like pi-Mp3)."""
    root = tmp_path / "media"
    make_wav(root / "music" / "Easy_Lemon.wav", 2.0)
    make_wav(root / "music" / "Carefree.wav", 3.0)
    make_wav(root / "jazz" / "Cool_Vibes.wav", 1.5)
    make_wav(root / "announcements" / "01_ding_dong.wav", 0.5)
    (root / "notes.txt").write_text("not audio")
    (root / "playlists").mkdir()
    (root / "playlists" / "mix.m3u").write_text(
        "#EXTM3U\n#EXTINF:1,Cool\n../jazz/Cool_Vibes.wav\n../music/Carefree.wav\n../missing/nope.mp3\n")
    return root


@pytest.fixture
def env(tmp_path, media, monkeypatch):
    vals = {"PA_MEDIA_DIRS": str(media), "PA_MOUNT_BASE": str(tmp_path / "nomounts"),
            "PA_DATA_DIR": str(tmp_path / "data"), "PA_RUN_DIR": str(tmp_path / "run"),
            "PA_MOCK_AUDIO": "1", "PA_MOCK_TRACK_S": "30", "PA_INOTIFY": "0", "PA_CHIME": "1"}
    for k, v in vals.items():
        monkeypatch.setenv(k, v)
    for k in ("PA_ADMIN_PIN", "PA_PTT_PIN", "PA_DUCK_MODE", "PA_DEFAULT_OUTPUT"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path
