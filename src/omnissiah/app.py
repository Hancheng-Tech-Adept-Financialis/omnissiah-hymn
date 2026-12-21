"""Application entry point, logging and silent packaged smoke test."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import logging.handlers
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

from . import APP_NAME, __version__
from .audio import PygamePlayer
from .config import Config, data_dir
from .detector import DetectorService, scan_python_processes
from .engine import HYMN_DURATION_S, HymnEngine, PythonProcess
from .winutil import SingleInstance, enable_dpi_awareness, resource_path

log = logging.getLogger("omnissiah")


def setup_logging() -> None:
    root_logger = logging.getLogger()
    if getattr(root_logger, "_omnissiah_configured", False):
        return
    root_logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        log_dir = data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(log_dir / "omnissiah-hymn.log", maxBytes=512 * 1024, backupCount=1, encoding="utf-8")
        fh.setFormatter(fmt)
        root_logger.addHandler(fh)
    except Exception:
        pass
    if sys.stdout is not None and os.environ.get("OMNISSIAH_HYMN_CONSOLE") == "1":
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root_logger.addHandler(sh)
    root_logger._omnissiah_configured = True  # type: ignore[attr-defined]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="OmnissiahHymn", description="机魂唤起 — 侦测 Python 并播放欧姆弥赛亚赞歌")
    parser.add_argument("--minimized", action="store_true", help="启动后只驻留托盘")
    parser.add_argument("--smoke-test", metavar="REPORT_JSON", help="无界面、静音自检并写入报告")
    return parser.parse_args(argv)


# ------------------------------------------------------------------ smoke test
class _FakeDetector:
    def __init__(self) -> None:
        self.procs: tuple[PythonProcess, ...] = ()

    def snapshot(self):
        return SimpleNamespace(procs=self.procs, last_scan=1.0, error=None)


class _FakePlayer:
    duration_s = HYMN_DURATION_S

    def __init__(self) -> None:
        self.busy = False
        self.volume = 0.0
        self.plays = 0
        self.stops = 0

    def play(self, volume: float) -> None:
        self.busy = True
        self.plays += 1
        self.set_volume(volume)

    def stop(self) -> None:
        self.busy = False
        self.stops += 1

    def set_volume(self, volume: float) -> None:
        self.volume = volume

    def is_busy(self) -> bool:
        return self.busy

    def position_s(self) -> float:
        return 12.5 if self.busy else -1.0

    def close(self) -> None:
        self.busy = False


def run_smoke_test(report_path: str) -> int:
    """Headless verification used for the packaged executable. Never touches a speaker."""
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    checks: list[dict[str, object]] = []

    def check(name: str, condition: bool, detail: object = "") -> bool:
        checks.append({"name": name, "ok": bool(condition), "detail": str(detail)[:500]})
        return bool(condition)

    # 1) Every bundled resource is present and non-empty.
    assets = {
        "assets/hymn.ogg": 1_000_000,
        "assets/emblem.png": 10_000,
        "assets/icon.ico": 10_000,
        "assets/icon.png": 10_000,
        "assets/vendor/lorc_cog.png": 1_000,
        "assets/vendor/lorc_omega.png": 1_000,
        "THIRD_PARTY_NOTICES.md": 300,
    }
    hashes: dict[str, str] = {}
    for rel, minimum in assets.items():
        path = resource_path(rel)
        exists = path.is_file()
        size = path.stat().st_size if exists else 0
        check(f"resource:{rel}", exists and size >= minimum, f"{size} bytes")
        if exists and rel in ("assets/hymn.ogg", "assets/icon.ico"):
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()

    # 2) Third-party modules actually made it into the bundle.
    try:
        import pygame  # noqa: F401
        import pystray  # noqa: F401
        import PIL  # noqa: F401

        check("modules:pygame,pystray,PIL", True, f"pygame {pygame.version.ver}")
    except Exception as exc:
        check("modules:pygame,pystray,PIL", False, repr(exc))

    # 2b) Native Windows process enumeration must work in the frozen executable.
    try:
        found = scan_python_processes(exclude_pids=())
        check("detector:process-scan", isinstance(found, tuple), f"found={len(found)} named Python processes")
    except Exception as exc:
        check("detector:process-scan", False, repr(exc))

    # 3) Decode and play through the dummy audio device.
    audio_ok = False
    try:
        player = PygamePlayer(resource_path("assets/hymn.ogg"))
        player.play(0.0)
        time.sleep(0.35)
        busy = player.is_busy()
        pos = player.position_s()
        player.set_volume(0.25)
        time.sleep(0.15)
        still_busy = player.is_busy()
        player.stop()
        time.sleep(0.12)
        stopped = not player.is_busy()
        player.close()
        audio_ok = check("audio:dummy-playback", busy and still_busy and stopped and player.duration_s > 190.0,
                         f"busy={busy}/{still_busy}, pos={pos}, stopped={stopped}, duration={player.duration_s}")
    except Exception as exc:
        check("audio:dummy-playback", False, repr(exc))

    # 4) State machine: idle -> python -> play -> python gone -> fade -> stop.
    logic_ok = False
    try:
        detector, player = _FakeDetector(), _FakePlayer()
        engine = HymnEngine(detector, player, volume=0.6)
        s = engine.tick(0.0)
        idle_ok = s.phase == "idle" and player.plays == 0
        detector.procs = (PythonProcess(4321, "python.exe"),)
        s = engine.tick(0.1)
        started = s.phase == "playing" and s.detected and player.plays == 1
        s = engine.tick(0.6)
        s = engine.tick(1.1)
        faded_in = s.phase == "playing" and abs(player.volume - 0.6) < 1e-3 and abs(s.fade - 1.0) < 1e-3
        detector.procs = ()
        s = engine.tick(1.2)
        fading = s.phase == "fading" and not s.detected
        s = engine.tick(3.0)
        s = engine.tick(4.0)
        s = engine.tick(5.0)
        ended = s.phase == "idle" and not player.busy and s.position_s == 0.0
        engine.shutdown()
        logic_ok = check("logic:detect-play-fade", bool(idle_ok and started and faded_in and fading and ended),
                         f"idle={idle_ok}, started={started}, full_volume={faded_in}, fading={fading}, ended={ended}")
    except Exception as exc:
        check("logic:detect-play-fade", False, repr(exc))

    all_ok = all(bool(c["ok"]) for c in checks)
    report = {
        "ok": all_ok,
        "version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "hymn_duration_s": HYMN_DURATION_S,
        "hashes": hashes,
        "checks": checks,
    }
    try:
        out = Path(report_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        log.error("could not write smoke report: %s", exc)
        return 2
    return 0 if all_ok else 1


# ------------------------------------------------------------------- normal run
def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.smoke_test:
        return run_smoke_test(args.smoke_test)

    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    setup_logging()
    log.info("starting %s %s frozen=%s executable=%s", APP_NAME, __version__, bool(getattr(sys, "frozen", False)), sys.executable)
    enable_dpi_awareness()

    instance = SingleInstance()
    if instance.already_running:
        log.info("another instance is already watching; asked it to show its window")
        return 0

    config = Config.load()
    detector = DetectorService(interval=0.35, exclude_pids=(os.getpid(),))
    player = PygamePlayer(resource_path("assets/hymn.ogg"))
    engine = HymnEngine(detector, player, silent=config.silent, volume=config.volume)

    import tkinter as tk
    from .ui import OmnissiahApp

    root = tk.Tk()
    app = OmnissiahApp(root, engine, config, instance, start_minimized=args.minimized)

    def on_tk_error(exc, value, tb):
        log.error("Tk callback exception", exc_info=(exc, value, tb))
        try:
            app._show_toast("内部小故障，已写入日志。", "error")
        except Exception:
            pass

    root.report_callback_exception = on_tk_error
    detector.start()
    try:
        root.mainloop()
    finally:
        detector.stop()
        engine.shutdown()
        instance.close()
        log.info("stopped")
    return 0


def run() -> int:
    try:
        return main()
    except SystemExit:
        raise
    except Exception as exc:
        try:
            setup_logging()
        except Exception:
            pass
        log.exception("fatal startup error")
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                f"机魂唤起启动失败：{exc}\n\n详细日志：{data_dir() / 'logs' / 'omnissiah-hymn.log'}",
                "机魂唤起",
                0x10,
            )
        except Exception:
            pass
        return 1
