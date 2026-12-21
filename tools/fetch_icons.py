"""Fetch two open-licensed icons from game-icons.net (Lorc, CC BY 3.0).

Single-purpose download helper, run at build time. No image synthesis here.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "assets" / "vendor"
ITEMS = {
    "lorc_cog.png": "https://game-icons.net/icons/ffffff/transparent/1x1/lorc/cog.png",
    "lorc_omega.png": "https://game-icons.net/icons/ffffff/transparent/1x1/lorc/omega.png",
}


def main() -> int:
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name, url in ITEMS.items():
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (OmnissiahHymn asset fetch)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        if len(data) < 1000:
            raise RuntimeError(f"suspiciously small icon: {name} ({len(data)} bytes)")
        (VENDOR / name).write_bytes(data)
        print(name, len(data), "bytes", "from", url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
