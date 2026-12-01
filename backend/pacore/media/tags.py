"""Tag + duration extraction (mutagen). Falls back to the file name."""
from __future__ import annotations

from pathlib import Path

try:
    import mutagen  # type: ignore
except Exception:  # pragma: no cover
    mutagen = None


def read_tags(p: Path) -> dict:
    out = {"title": p.stem.replace("_", " "), "artist": "", "album": "", "duration": 0.0}
    if mutagen is None:
        return out
    try:
        f = mutagen.File(p, easy=True)
    except Exception:
        return out
    if f is None:
        return out
    info = getattr(f, "info", None)
    if info is not None and getattr(info, "length", None):
        out["duration"] = round(float(info.length), 1)
    tags = f.tags or {}
    try:
        for k in ("title", "artist", "album"):
            v = tags.get(k)
            if v:
                out[k] = str(v[0])
    except Exception:
        pass
    return out
