"""Small ffmpeg helpers: duration of a media file and a cover picture (thumbnail)."""
import os, re, shutil, subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent
_EXE = ".exe" if os.name == "nt" else ""
_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
AUDIO_EXT = {".mp3", ".m4a", ".opus", ".ogg", ".wav", ".flac", ".aac"}


def ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    f = BASE / "ffmpeg_bin" / ("ffmpeg" + _EXE)
    return str(f) if f.exists() else None


def _run(cmd, timeout):
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}      # no console window flash on Windows
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)


def duration(path):
    """Length in seconds (int) or None."""
    ff = ffmpeg()
    if not ff:
        return None
    try:
        r = _run([ff, "-hide_banner", "-i", str(path)], 30)
    except (OSError, subprocess.SubprocessError):
        return None
    m = _DUR.search(r.stderr or "")
    if not m:
        return None
    return int(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)))


def make_cover(path, out, dur=None):
    """Write a small jpg picture for a media file. Videos: a frame; audio: the embedded cover if there is one."""
    ff = ffmpeg()
    if not ff:
        return False
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    audio = Path(path).suffix.lower() in AUDIO_EXT
    seeks = [None] if audio else [str(max(0, min(3, (dur or 6) // 3))), "0"]
    for sk in seeks:
        cmd = [ff, "-y", "-loglevel", "error"] + (["-ss", sk] if sk is not None else []) + \
              ["-i", str(path), "-an", "-frames:v", "1", "-vf", "scale=480:-2", str(out)]
        try:
            _run(cmd, 40)
        except (OSError, subprocess.SubprocessError):
            pass
        if out.exists() and out.stat().st_size > 200:
            return True
        out.unlink(missing_ok=True)
    return False
