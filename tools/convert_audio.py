"""Convert a locally obtained source_bilibili.m4s into assets/hymn.ogg.

Run only on audio you are entitled to use. The resulting OGG is ignored by git.
Requires: pip install -r requirements-build.txt
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    try:
        import imageio_ffmpeg
    except ImportError:
        print("Missing imageio-ffmpeg. Run: pip install -r requirements-build.txt", file=sys.stderr)
        return 2
    source = ROOT / "assets" / "source_bilibili.m4s"
    target = ROOT / "assets" / "hymn.ogg"
    if not source.is_file():
        print(f"Source audio not found: {source}\nRun tools/fetch_audio.py first (only where you have the right to use it).", file=sys.stderr)
        return 1
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
        "-i", str(source), "-vn", "-map_metadata", "-1",
        "-c:a", "libvorbis", "-q:a", "6", str(target),
    ]
    print("Converting locally, output:", target)
    subprocess.check_call(cmd)
    print("Done:", target.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
