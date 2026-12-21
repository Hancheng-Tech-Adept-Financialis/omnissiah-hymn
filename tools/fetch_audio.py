"""Fetch the soundtrack of BV1dd4y157WM for the local Omnissiah Hymn app.

Build-time helper only. It reads Bilibili's public play-info endpoint, downloads
the highest-bandwidth DASH audio track into assets/, and records provenance.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
BVID = "BV1dd4y157WM"
PAGE_URL = f"https://www.bilibili.com/video/{BVID}/"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def get(url: str, headers: dict[str, str] | None = None) -> bytes:
    h = {
        "User-Agent": UA,
        "Referer": PAGE_URL,
        "Origin": "https://www.bilibili.com",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=40, context=ssl.create_default_context()) as r:
        raw = r.read()
        enc = r.headers.get("Content-Encoding")
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            import zlib
            raw = zlib.decompress(raw)
        return raw


def main() -> int:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    ASSETS.mkdir(exist_ok=True)

    # 1) Page metadata: video title, cid and attribution.
    html = get(PAGE_URL, {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}).decode("utf-8", "replace")
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S)
    title = title_m.group(1).strip() if title_m else ""
    desc_m = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', html)
    desc = desc_m.group(1) if desc_m else ""
    # The state's videoData/cid fields are stable across page layout changes.
    cid_m = re.search(r'"cid":(\d+)', html)
    if not cid_m:
        raise RuntimeError("Could not locate cid on the video page")
    cid = cid_m.group(1)
    duration_m = re.search(r'"duration":(\d+)', html)
    print("title:", title)
    print("cid:", cid)

    # 2) Play info, asking for DASH audio.
    api = (
        "https://api.bilibili.com/x/player/playurl"
        f"?bvid={BVID}&cid={cid}&qn=80&fnver=0&fnval=4048&fourk=1"
    )
    info = json.loads(get(api, {"Accept": "application/json, text/plain, */*"}).decode("utf-8"))
    if info.get("code") != 0:
        raise RuntimeError(f"playurl failed: {info.get('code')} {info.get('message')}")
    data = info["data"]
    audios = data.get("dash", {}).get("audio") or []
    if not audios:
        raise RuntimeError("No DASH audio tracks in playurl response")
    for a in audios:
        print(f"track id={a.get('id')} bandwidth={a.get('bandwidth')} codecs={a.get('codecs')}")
    best = max(audios, key=lambda a: (a.get("bandwidth") or 0, a.get("id") or 0))
    urls = []
    for key in ("baseUrl", "base_url", "backupUrl", "backup_url"):
        value = best.get(key)
        if isinstance(value, list):
            urls.extend(value)
        elif value:
            urls.append(value)
    if not urls:
        raise RuntimeError("Selected audio has no URL")

    # 3) Download. The CDN mirror used here answers HTTP 567 to a bare GET and
    # HTTP 206 to a ranged GET, so always ask for a byte range from zero.
    raw_path = ASSETS / "source_bilibili.m4s"
    last_error = None
    total = 0
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": UA,
                    "Referer": PAGE_URL,
                    "Origin": "https://www.bilibili.com",
                    "Accept": "*/*",
                    "Accept-Encoding": "identity",
                    "Range": "bytes=0-",
                },
            )
            with urllib.request.urlopen(req, timeout=120, context=ssl.create_default_context()) as r:
                print("download status:", r.status, "content-type:", r.headers.get("Content-Type"), "length:", r.headers.get("Content-Length"))
                total = 0
                with raw_path.open("wb") as f:
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        total += len(chunk)
            if total >= 500_000:
                break
            last_error = RuntimeError(f"Downloaded audio is implausibly small: {total} bytes")
            total = 0
        except Exception as exc:  # try the next CDN mirror
            last_error = exc
            print("mirror failed:", type(exc).__name__, str(exc)[:120])
            total = 0
    print("saved:", raw_path.name, total, "bytes")
    if total < 500_000:
        raise RuntimeError(f"Could not download audio: {last_error}")

    meta = {
        "bvid": BVID,
        "url": PAGE_URL,
        "title": title,
        "description": desc,
        "cid": cid,
        "uploader": "歌者的诗云",
        "audio_stream_id": best.get("id"),
        "audio_bandwidth_bps": best.get("bandwidth"),
        "audio_codecs": best.get("codecs"),
        "source_duration_s": duration_m.group(1) if duration_m else None,
        "source_note": "页面简介标注：原唱 War Cant of Mars，作者 TheAna。该视频为战锤40K机械神教颂歌混剪。",
        "raw_file": raw_path.name,
    }
    (ASSETS / "source.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
