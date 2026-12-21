"""Tk dashboard + pystray tray for 机魂唤起.

The whole window is one custom-drawn Canvas. That keeps the Warhammer-inspired
look consistent without external UI libraries, and keeps the CPU cost tiny.
"""
from __future__ import annotations

import logging
import math
import os
import queue
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageTk

from . import APP_ID, APP_NAME, __version__
from .config import Config
from .engine import FADE_IN_S, HYMN_DURATION_S, EngineSnapshot, HymnEngine, clamp
from .winutil import is_autostart_enabled, resource_path, set_autostart

if TYPE_CHECKING:  # pragma: no cover
    from .winutil import SingleInstance

log = logging.getLogger(__name__)

W, H = 900, 672
BG = "#090706"
CARD = "#14100d"
CARD_BORDER = "#3d2f20"
CARD_INNER = "#261c14"
GOLD = "#d2a552"
GOLD_BRIGHT = "#f4d487"
GOLD_PALE = "#ffe7aa"
PARCHMENT = "#efe2c5"
MUTED = "#ad9a7b"
DIM = "#7f6e57"

YAHEI = "Microsoft YaHei UI"
GEORGIA = "Georgia"
CONSOLAS = "Consolas"
SEGOE = "Segoe UI"


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def blend(c1: str, c2: str, t: float) -> str:
    t = clamp(t, 0.0, 1.0)
    a, b = _rgb(c1), _rgb(c2)
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def fmt_time(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


class OmnissiahApp:
    def __init__(
        self,
        root: tk.Tk,
        engine: HymnEngine,
        config: Config,
        single_instance: "SingleInstance | None" = None,
        *,
        start_minimized: bool = False,
    ) -> None:
        self.root = root
        self.engine = engine
        self.config = config
        self.single_instance = single_instance
        self.actions: "queue.Queue[str]" = queue.Queue()
        self._closing = False
        self._visible = True
        self._hide_notified = False
        self._toast: str | None = None
        self._toast_kind = "info"
        self._toast_until = 0.0
        self._hover: str | None = None
        self._pressed: str | None = None
        self._dragging_volume = False
        self._font_cache: dict[tuple[Any, ...], tkfont.Font] = {}
        self._energy = 0.0
        self._last_frame = time.monotonic()
        self._last_tray_title: str | None = None
        self._last_logged_state: tuple[str, int, bool] | None = None
        self.tray = None
        self._tray_thread: threading.Thread | None = None

        try:
            self._scaling = max(1.0, min(3.5, float(root.winfo_fpixels("1i")) / 96.0))
        except Exception:
            self._scaling = 1.0
        self.S = self._scaling

        root.configure(bg=BG)
        root.title("机魂唤起 · 欧姆弥赛亚赞歌")
        root.resizable(False, False)
        try:
            root.iconbitmap(default=str(resource_path("assets/icon.ico")))
        except Exception:
            log.debug("window icon could not be set", exc_info=True)
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

        self.canvas = tk.Canvas(root, width=self.p(W), height=self.p(H), bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        # Images: real open-licensed artwork loaded once, not redrawn each frame.
        emblem_src = Image.open(resource_path("assets/emblem.png")).convert("RGBA")
        self._emblem_photo = ImageTk.PhotoImage(emblem_src.resize((self.p(256), self.p(256)), Image.Resampling.LANCZOS))
        icon_src = Image.open(resource_path("assets/icon.png")).convert("RGBA")
        self._header_photo = ImageTk.PhotoImage(icon_src.resize((self.p(58), self.p(58)), Image.Resampling.LANCZOS))

        self._slider_x1, self._slider_x2, self._slider_cy = 512.0, 762.0, 448.0
        self._button_boxes = {
            "audition": (478.0, 580.0, 632.0, 628.0),
            "hide": (644.0, 580.0, 776.0, 628.0),
            "exit": (788.0, 580.0, 872.0, 628.0),
        }
        self._toggle_boxes = {
            "silent": (394.0, 480.0, 625.0, 528.0),
            "autostart": (652.0, 480.0, 862.0, 528.0),
        }
        try:
            self.autostart = bool(is_autostart_enabled())
        except Exception:
            self.autostart = False

        self._draw_static()
        self._bind_events()
        root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self._setup_tray()

        # Place the window in the middle of the usable screen.
        root.update_idletasks()
        try:
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            x = max(0, (sw - self.p(W)) // 2)
            y = max(0, (sh - self.p(H)) // 2 - self.p(20))
            root.geometry(f"{self.p(W)}x{self.p(H)}+{x}+{y}")
        except Exception:
            root.geometry(f"{self.p(W)}x{self.p(H)}")

        if single_instance is not None:
            single_instance.watch_show_requests(lambda: self.actions.put("show"))

        if start_minimized and self.tray is not None:
            self._visible = False
            root.withdraw()
        self._draw_dynamic(self.engine.snapshot(), time.monotonic())
        root.after(50, self._loop)

    # --------------------------------------------------------------- scaling/ui
    def p(self, value: float) -> int:
        return int(round(value * self.S))

    def font(self, size: float, family: str = YAHEI, weight: str = "normal") -> tuple[str, int, str]:
        return (family, -max(6, self.p(size)), weight)

    def _rr(self, x1: float, y1: float, x2: float, y2: float, r: float, **kw: Any) -> int:
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return self.canvas.create_polygon(*[self.p(v) for v in pts], smooth=True, splinesteps=24, **kw)

    def _line(self, x1: float, y1: float, x2: float, y2: float, fill: str, width: float = 1.0, **kw: Any) -> int:
        return self.canvas.create_line(self.p(x1), self.p(y1), self.p(x2), self.p(y2), fill=fill, width=max(1, self.p(width)), **kw)

    def _text(self, x: float, y: float, text: str, font: tuple[str, int, str], fill: str, anchor: str = "nw", **kw: Any) -> int:
        return self.canvas.create_text(self.p(x), self.p(y), text=text, font=font, fill=fill, anchor=anchor, **kw)

    def _measure(self, text: str, font: tuple[str, int, str]) -> int:
        f = self._font_cache.get(font)
        if f is None:
            f = tkfont.Font(font=font)
            self._font_cache[font] = f
        return f.measure(text)

    def _fit_text(self, text: str, font: tuple[str, int, str], max_logical_width: float) -> str:
        limit = self.p(max_logical_width)
        if self._measure(text, font) <= limit:
            return text
        ell = "…"
        while len(text) > 1 and self._measure(text + ell, font) > limit:
            text = text[:-1]
        return text.rstrip() + ell

    # ------------------------------------------------------------- static layers
    def _draw_static(self) -> None:
        c = self.canvas
        # Header
        c.create_image(self.p(30), self.p(24), anchor="nw", image=self._header_photo)
        self._text(104, 17, "机魂唤起", self.font(27, YAHEI, "bold"), "#f2e5c8")
        self._text(106, 61, "OMNISSIAH HYMN   //   欧姆弥赛亚赞歌", self.font(9.5, YAHEI, "bold"), "#b39a63")
        self._line(28, 96, 872, 96, "#382a1d", 1.0)
        self._line(28, 96, 118, 96, "#a68143", 1.6)

        # Three card surfaces with a soft offset shadow.
        for (x1, y1, x2, y2) in ((28, 112, 352, 548), (372, 112, 872, 392), (372, 408, 872, 548)):
            self._rr(x1 + 2, y1 + 4, x2 + 2, y2 + 4, 12, fill="#040303", outline="")
            self._rr(x1, y1, x2, y2, 12, fill=CARD, outline=CARD_BORDER)
            self._rr(x1 + 5, y1 + 5, x2 - 5, y2 - 5, 9, fill="", outline=CARD_INNER)

        # Left hero card
        self._text(190, 137, "+++   DEUS OMNISSIAH   +++", self.font(10, GEORGIA, "bold"), "#c9a763", "center")
        self._line(45, 137, 72, 137, "#5e4829", 1.0)
        self._line(308, 137, 335, 137, "#5e4829", 1.0)
        c.create_image(self.p(190), self.p(292), image=self._emblem_photo, anchor="center")
        binary = "01001111 01001101 01001110 01001001 01010011 01010011 01001001 01000001 01001000"
        self._text(190, 474, binary, self.font(6.5, CONSOLAS, "normal"), "#806a4b", "center")
        self._text(190, 502, "万 机 之 神   ·   机 魂 永 燃", self.font(10, YAHEI, "bold"), "#b99a60", "center")

        # Status card static furniture
        self._text(398, 134, "COGITATOR ARRAY   //   沉思者阵列", self.font(9.5, YAHEI, "bold"), "#b59d6b")
        self._line(786, 148, 786, 262, "#35281c", 1.0)
        self._line(398, 305, 846, 305, "#2e2319", 1.0)

        # Settings card static furniture
        self._text(398, 414, "RITES   //   仪轨设置", self.font(8.5, YAHEI, "bold"), "#927b58")
        self._text(398, 446, "圣歌音量", self.font(11, YAHEI, "bold"), "#dccaa7", "w")
        self._line(398, 470, 846, 470, "#2e2319", 1.0)

    # ------------------------------------------------------------------- events
    def _bind_events(self) -> None:
        c = self.canvas
        c.bind("<Motion>", self._on_motion)
        c.bind("<Button-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Leave>", self._on_leave)
        c.bind("<MouseWheel>", self._on_wheel)
        self.root.bind("<Left>", lambda e: self._nudge_volume(-0.05))
        self.root.bind("<Right>", lambda e: self._nudge_volume(0.05))
        self.root.bind("<Escape>", lambda e: self.hide_to_tray())
        self.root.bind("m", lambda e: self._toggle_silent())
        self.root.bind("M", lambda e: self._toggle_silent())

    def _hit(self, x: float, y: float) -> str | None:
        for name, (x1, y1, x2, y2) in self._button_boxes.items():
            if x1 <= x <= x2 and y1 <= y <= y2:
                return name
        if self._slider_x1 - 14 <= x <= self._slider_x2 + 14 and self._slider_cy - 20 <= y <= self._slider_cy + 20:
            return "volume"
        for name, (x1, y1, x2, y2) in self._toggle_boxes.items():
            if x1 <= x <= x2 and y1 <= y <= y2:
                return name
        return None

    def _logical(self, event: Any) -> tuple[float, float]:
        return event.x / self.S, event.y / self.S

    def _set_hover(self, hit: str | None) -> None:
        if hit != self._hover:
            self._hover = hit
            try:
                self.canvas.configure(cursor="hand2" if hit else "")
            except Exception:
                pass
            self._redraw_now()

    def _on_motion(self, event: Any) -> None:
        x, y = self._logical(event)
        if self._dragging_volume:
            self._set_volume_from_x(x)
            return
        self._set_hover(self._hit(x, y))

    def _on_leave(self, _event: Any) -> None:
        if not self._dragging_volume:
            self._set_hover(None)

    def _on_press(self, event: Any) -> None:
        x, y = self._logical(event)
        hit = self._hit(x, y)
        if hit == "volume":
            self._dragging_volume = True
            self._set_hover("volume")
            self._set_volume_from_x(x)
            return
        if hit:
            self._pressed = hit
            self._hover = hit
            self._redraw_now()

    def _on_drag(self, event: Any) -> None:
        if not self._dragging_volume:
            return
        x, _y = self._logical(event)
        self._set_volume_from_x(x)

    def _on_release(self, event: Any) -> None:
        if self._dragging_volume:
            self._dragging_volume = False
            self.config.volume = self.engine.volume
            self.config.save()
            self._redraw_now()
            return
        x, y = self._logical(event)
        hit = self._hit(x, y)
        pressed = self._pressed
        self._pressed = None
        if pressed and pressed == hit:
            self._activate(pressed)
        else:
            self._redraw_now()

    def _on_wheel(self, event: Any) -> None:
        delta = event.delta
        if not delta:
            return
        self._nudge_volume(0.05 if delta > 0 else -0.05)

    def _activate(self, name: str) -> None:
        if name == "audition":
            self._primary_action()
        elif name == "hide":
            self.hide_to_tray()
        elif name == "exit":
            self.quit_app()
        elif name == "silent":
            self._toggle_silent()
        elif name == "autostart":
            self._toggle_autostart()

    def _set_volume_from_x(self, x: float) -> None:
        value = clamp((x - self._slider_x1) / (self._slider_x2 - self._slider_x1), 0.0, 1.0)
        value = round(value, 2)
        self.engine.set_volume(value)
        self.config.volume = value
        self._redraw_now()

    def _nudge_volume(self, delta: float) -> None:
        value = round((round(self.engine.volume * 100) + int(round(delta * 100))) / 100.0, 2)
        self.engine.set_volume(clamp(value, 0.0, 1.0))
        self.config.volume = self.engine.volume
        self.config.save()
        self._redraw_now()

    # ---------------------------------------------------------------- cmd/toggles
    def _primary_action(self) -> None:
        snap = self.engine.snapshot()
        if snap.phase == "error":
            self.engine.retry_audio()
        else:
            self.engine.toggle_audition()
        self._redraw_now()

    def _toggle_silent(self) -> None:
        new_value = not self.engine.silent
        self.engine.set_silent(new_value)
        self.config.silent = new_value
        self.config.save()
        self._redraw_now()

    def _toggle_autostart(self) -> None:
        wanted = not self.autostart
        try:
            set_autostart(wanted)
            self.autostart = bool(is_autostart_enabled())
            if self.autostart != wanted:
                raise OSError("启动项写入后未生效")
            self._show_toast("已开启随 Windows 启动。" if wanted else "已关闭随 Windows 启动。", "info")
        except Exception as exc:
            log.exception("autostart change failed")
            try:
                self.autostart = bool(is_autostart_enabled())
            except Exception:
                pass
            self._show_toast(f"无法修改开机启动：{exc}", "error", 5.0)
        self._redraw_now()

    def _show_toast(self, text: str, kind: str = "info", seconds: float = 3.5) -> None:
        self._toast = text
        self._toast_kind = kind
        self._toast_until = time.monotonic() + seconds

    def _drain_actions(self) -> None:
        while True:
            try:
                action = self.actions.get_nowait()
            except queue.Empty:
                return
            if action == "show":
                self.show_window()
            elif action == "quit":
                self.quit_app()
                return
            elif action == "toggle_audition":
                self._primary_action()
            elif action == "toggle_silent":
                self._toggle_silent()
            elif action == "toggle_autostart":
                self._toggle_autostart()

    # -------------------------------------------------------------------- window
    def _redraw_now(self) -> None:
        if self._closing or not self._visible:
            return
        try:
            self._draw_dynamic(self.engine.snapshot(), time.monotonic())
        except Exception:
            log.exception("dynamic redraw failed")

    def hide_to_tray(self) -> None:
        if self._closing:
            return
        if self.tray is None:
            self.quit_app()
            return
        self._visible = False
        self._hover = None
        self._pressed = None
        self.root.withdraw()
        if not self._hide_notified:
            self._hide_notified = True
            try:
                self.tray.notify("机魂仍在守望。右键托盘图标可试听、静音、退出。", "机魂唤起")
            except Exception:
                pass

    def show_window(self) -> None:
        if self._closing:
            return
        self._visible = True
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.attributes("-topmost", True)
            self.root.after(120, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass
        try:
            self.root.focus_force()
        except Exception:
            pass
        self._redraw_now()

    def quit_app(self) -> None:
        if self._closing:
            return
        self._closing = True
        log.info("quitting")
        try:
            self.config.volume = self.engine.volume
            self.config.silent = self.engine.silent
            self.config.save()
        except Exception:
            pass
        try:
            self.engine.shutdown()
        except Exception:
            log.exception("engine shutdown failed")
        if self.single_instance is not None:
            try:
                self.single_instance.close()
            except Exception:
                pass
        if self.tray is not None:
            try:
                self.tray.visible = False
            except Exception:
                pass
            try:
                self.tray.stop()
            except Exception:
                pass
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------------------------------------------------------------------- tray
    def _tray_title(self, snap: EngineSnapshot) -> str:
        if snap.phase == "error":
            return "机魂唤起 · 圣歌受阻，仍在守望"
        if snap.phase == "playing":
            if snap.detected and not snap.silent:
                return "机魂唤起 · Python 在跑，正在歌咏"
            return "机魂唤起 · 正在试听圣歌"
        if snap.phase == "fading":
            return "机魂唤起 · 余韵收束中"
        if snap.detected and snap.silent:
            return "机魂唤起 · 静默监视（侦测到 Python）"
        return "机魂唤起 · 守望中"

    def _setup_tray(self) -> None:
        if os.environ.get("OMNISSIAH_HYMN_NO_TRAY") == "1":
            log.info("tray disabled by environment")
            return
        try:
            import pystray
        except Exception:
            log.exception("pystray unavailable; running without tray")
            return

        def post(action: str):
            return lambda _icon, _item: self.actions.put(action)

        try:
            menu = pystray.Menu(
                pystray.MenuItem("显示机魂控制台", post("show"), default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("试听圣歌 / 停止试听", post("toggle_audition"), checked=lambda _item: bool(self.engine.audition)),
                pystray.MenuItem("静默模式（只监视，不出声）", post("toggle_silent"), checked=lambda _item: bool(self.engine.silent)),
                pystray.MenuItem("随 Windows 启动", post("toggle_autostart"), checked=lambda _item: bool(self.autostart)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", post("quit")),
            )
            image = Image.open(resource_path("assets/icon.png")).convert("RGBA")
            icon = pystray.Icon(APP_NAME, image, "机魂唤起 · 守望中", menu)
            self.tray = icon

            def run_tray() -> None:
                try:
                    icon.run()
                except Exception:
                    log.exception("tray icon loop stopped unexpectedly")

            self._tray_thread = threading.Thread(target=run_tray, name="omnissiah-tray", daemon=True)
            self._tray_thread.start()
        except Exception:
            log.exception("could not create tray icon")
            self.tray = None

    def _update_tray(self, snap: EngineSnapshot) -> None:
        if self.tray is None:
            return
        title = self._tray_title(snap)
        if title == self._last_tray_title:
            return
        self._last_tray_title = title
        try:
            self.tray.title = title
        except Exception:
            log.debug("tray title update failed", exc_info=True)

    # -------------------------------------------------------------------- loop
    def _energy_target(self, snap: EngineSnapshot) -> float:
        if snap.phase == "playing":
            return 1.0
        if snap.phase == "fading":
            return 0.30
        if snap.phase == "error":
            return 0.10
        if snap.phase == "idle" and snap.detected:
            return 0.16
        return 0.0

    def _loop(self) -> None:
        if self._closing:
            return
        try:
            now = time.monotonic()
            dt = clamp(now - self._last_frame, 0.0, 0.25)
            self._last_frame = now
            self._drain_actions()
            if self._closing:
                return
            snap = self.engine.tick(now)
            state = (snap.phase, len(snap.procs), snap.silent)
            if state != self._last_logged_state:
                log.info("state phase=%s python=%d silent=%s", snap.phase, len(snap.procs), snap.silent)
                self._last_logged_state = state
            target = self._energy_target(snap)
            self._energy += (target - self._energy) * min(1.0, dt * 6.0)
            self._update_tray(snap)
            if self._visible:
                self._draw_dynamic(snap, now)
        except Exception:
            log.exception("frame loop error")
        finally:
            if not self._closing:
                try:
                    self.root.after(60, self._loop)
                except Exception:
                    pass

    # ------------------------------------------------------------------ dynamic
    def _status_view(self, snap: EngineSnapshot) -> dict[str, str]:
        n = len(snap.procs)
        detected = snap.detected
        if snap.phase == "error":
            error = " ".join((snap.error or "未知错误").split())
            return {
                "headline": "圣歌机魂受滞",
                "headline_color": "#f2a38f",
                "english": "THE CANTICLE IS SILENCED · RETRY THE RITE",
                "desc": f"声卡仪轨受阻：{error}",
                "tagline": "THE RITE IS INTERRUPTED",
                "pill": "圣歌受阻",
                "dot": "#e07663",
                "pill_text": "#f3c0b3",
            }
        if snap.phase == "fading":
            if detected and snap.silent:
                desc = "静默模式已开启，圣歌正在收束。"
            elif detected:
                desc = "机魂渐息，圣歌余韵正在散去。"
            else:
                desc = "献歌已毕，余韵正在散去。"
            return {
                "headline": "机魂归寂……",
                "headline_color": "#d6b77e",
                "english": "THE MACHINE SPIRIT RETURNS TO SLUMBER",
                "desc": desc,
                "tagline": "RETURNING TO SILENCE",
                "pill": "余韵收束",
                "dot": "#d2a552",
                "pill_text": "#e6ca93",
            }
        if snap.phase == "playing":
            if detected and not snap.silent:
                desc = f"侦测到 {n} 个 Python 进程正在运行，圣歌自动响起。"
                return {
                    "headline": "机魂已苏醒",
                    "headline_color": GOLD_BRIGHT,
                    "english": "PRAISE THE OMNISSIAH · THE SPIRIT AWAKENS",
                    "desc": desc,
                    "tagline": "THE OMNISSIAH IS PRAISED",
                    "pill": "正在歌咏",
                    "dot": GOLD_PALE,
                    "pill_text": GOLD_PALE,
                }
            desc = "静默模式开启；当前为手动试听。" if (detected and snap.silent) else "手动试听 · 欧姆弥赛亚赞歌。"
            return {
                "headline": "圣歌试听中",
                "headline_color": "#f0d27f",
                "english": "MANUAL AUDITION · A HYMN FOR THE MACHINE GOD",
                "desc": desc,
                "tagline": "A HYMN FOR THE MACHINE GOD",
                "pill": "正在试听",
                "dot": GOLD_PALE,
                "pill_text": GOLD_PALE,
            }
        if detected and snap.silent:
            return {
                "headline": "静默监视中",
                "headline_color": "#d5cfbd",
                "english": "SILENT WATCH · THE SPIRIT STIRS UNHEARD",
                "desc": f"侦测到 {n} 个 Python 进程；静默模式开启，未出声。",
                "tagline": "SILENT WATCH",
                "pill": "静默监视",
                "dot": "#a1b1ac",
                "pill_text": "#c9d0c7",
            }
        if detected:
            return {
                "headline": "机魂萌动",
                "headline_color": GOLD_BRIGHT,
                "english": "THE MACHINE SPIRIT STIRS · PREPARING THE HYMN",
                "desc": f"侦测到 {n} 个 Python 进程，正在唤醒圣歌……",
                "tagline": "THE SPIRIT STIRS",
                "pill": "正在唤醒",
                "dot": GOLD_PALE,
                "pill_text": GOLD_PALE,
            }
        return {
            "headline": "机魂沉眠",
            "headline_color": "#efe2c5",
            "english": "AWAITING THE MACHINE SPIRIT",
            "desc": "未侦测到 Python 进程。机魂正在聆听……",
            "tagline": "AWAITING THE MACHINE SPIRIT",
            "pill": "机魂守望中",
            "dot": "#c9a258",
            "pill_text": "#d8be8a",
        }

    def _draw_dynamic(self, snap: EngineSnapshot, now: float) -> None:
        c = self.canvas
        c.delete("dyn")
        energy = clamp(self._energy, 0.0, 1.0)
        self._draw_aura(now, energy)
        self._draw_header_pill(snap)

        view = self._status_view(snap)
        n = len(snap.procs)
        detected = snap.detected

        # Headline with a small engraved shadow.
        headline_font = self.font(33, YAHEI, "bold")
        self._text(399.2, 165.8, view["headline"], headline_font, "#060504", tags="dyn")
        self._text(398, 164, view["headline"], headline_font, view["headline_color"], tags="dyn")
        self._text(399, 220, self._fit_text(view["english"], self.font(9.3, GEORGIA, "bold"), 376), self.font(9.3, GEORGIA, "bold"), "#c5a769", tags="dyn")
        desc_font = self.font(11, YAHEI, "normal")
        self._text(399, 245, self._fit_text(view["desc"], desc_font, 376), desc_font, "#d2c2a4", tags="dyn")

        if snap.procs:
            parts = [f"{p.name} #{p.pid}" for p in snap.procs[:3]]
            if len(snap.procs) > 3:
                parts.append(f"+{len(snap.procs) - 3}")
            proc_text = "活动机魂：" + "  ·  ".join(parts)
            proc_color = "#c9aa71"
        else:
            proc_text = "活动机魂：无"
            proc_color = "#917f65"
        proc_font = self.font(9.2, YAHEI, "normal")
        self._text(399, 275, self._fit_text(proc_text, proc_font, 376), proc_font, proc_color, tags="dyn")

        # Right-hand process counter
        if n > 99:
            number = "99+"
            num_font = self.font(34, GEORGIA, "bold")
        else:
            number = str(n)
            num_font = self.font(46, GEORGIA, "bold")
        if snap.phase == "error" and detected:
            num_color = "#e08b7a"
        elif snap.phase == "playing" and snap.audition and not (detected and not snap.silent):
            num_color = "#f0d27f" if detected else "#8d7a5d"
        elif detected:
            num_color = GOLD_BRIGHT if (snap.phase == "playing" and not snap.silent) else "#d5c9aa"
        else:
            num_color = "#6f5e48"
        self._text(828, 191, number, num_font, num_color, "center", tags="dyn")
        self._text(828, 231, "PYTHON", self.font(8.8, CONSOLAS, "bold"), "#a28a62", "center", tags="dyn")
        self._text(828, 246, "PROCESSES", self.font(7.4, CONSOLAS, "normal"), "#7e6c54", "center", tags="dyn")

        # Now-playing strip
        self._text(398, 323, "♪  欧姆弥赛亚赞歌  ·  War Cant of Mars", self.font(9.4, YAHEI, "bold"), "#d9c59d", "w", tags="dyn")
        active_phase = snap.phase in ("playing", "fading")
        pos = snap.position_s if active_phase else 0.0
        dur = snap.duration_s or HYMN_DURATION_S
        ratio = clamp(pos / dur if dur > 0 else 0.0, 0.0, 1.0)
        time_text = f"{fmt_time(pos)} / {fmt_time(dur)}"
        self._text(846, 323, time_text, self.font(9.5, CONSOLAS, "bold"), "#c9b58c", "e", tags="dyn")
        # progress track + fill
        self._rr(398, 343, 846, 350, 3.5, fill="#2b2118", outline="", tags="dyn")
        if active_phase and ratio > 0.0:
            fill_end = min(846.0, max(398.0 + 8.0, 398.0 + ratio * 448.0))
            fill_color = "#f2cf7c" if snap.phase == "playing" else "#bd9a5c"
            self._rr(398, 343, fill_end, 350, 3.5, fill=fill_color, outline="", tags="dyn")
            kx = 398.0 + ratio * 448.0
            c.create_oval(self.p(kx - 4.5), self.p(346.5 - 4.5), self.p(kx + 4.5), self.p(346.5 + 4.5), fill="#fff0be", outline="#8d6b30", width=max(1, self.p(0.8)), tags="dyn")

        self._draw_settings(snap)
        self._draw_footer(now)
        self._draw_buttons(snap)

    def _draw_aura(self, now: float, energy: float) -> None:
        c = self.canvas
        cx, cy = 190.0, 292.0
        if energy <= 0.015:
            c.create_oval(self.p(cx - 127), self.p(cy - 127), self.p(cx + 127), self.p(cy + 127), outline="#261d15", width=max(1, self.p(1.0)), tags="dyn")
            return
        pulse = (math.sin(now * 3.4) + 1.0) / 2.0
        ring = blend("#2b2017", "#d9ab57", energy)
        ring2 = blend("#241a13", "#8c652f", energy)
        c.create_oval(self.p(cx - 130), self.p(cy - 130), self.p(cx + 130), self.p(cy + 130), outline=ring2, width=max(1, self.p(1.0)), tags="dyn")
        grow = 1.5 * pulse * energy
        c.create_oval(self.p(cx - 127 - grow), self.p(cy - 127 - grow), self.p(cx + 127 + grow), self.p(cy + 127 + grow), outline=ring, width=max(1, self.p(1.0 + energy * 0.5)), tags="dyn")
        # Rotating ritual ticks; only visible once the cog spirit stirs.
        rotation = now * (0.35 * energy + 0.05)
        for i in range(48):
            angle = i * (2.0 * math.pi / 48.0) + rotation
            major = (i % 4 == 0)
            r1 = 131.0 if major else 134.0
            r2 = 139.5
            x1, y1 = cx + r1 * math.cos(angle), cy + r1 * math.sin(angle)
            x2, y2 = cx + r2 * math.cos(angle), cy + r2 * math.sin(angle)
            col = blend("#241c15", "#f4cc78" if major else "#b48a4e", energy)
            c.create_line(self.p(x1), self.p(y1), self.p(x2), self.p(y2), fill=col, width=max(1, self.p(1.3 if major else 0.9)), tags="dyn")

    def _draw_header_pill(self, snap: EngineSnapshot) -> None:
        c = self.canvas
        view = self._status_view(snap)
        x1, y1, x2, y2 = 688.0, 30.0, 872.0, 64.0
        self._rr(x1, y1, x2, y2, 17, fill="#15110e", outline="#493924", tags="dyn")
        # status dot with a soft ring while music plays
        dot_color = view["dot"]
        cx, cy = 708.0, 47.0
        if snap.phase == "playing":
            pulse = (math.sin(time.monotonic() * 4.0) + 1.0) / 2.0
            r_outer = 7.0 + pulse * 1.5
            c.create_oval(self.p(cx - r_outer), self.p(cy - r_outer), self.p(cx + r_outer), self.p(cy + r_outer), outline=blend("#5a4527", dot_color, 0.5), width=max(1, self.p(0.9)), tags="dyn")
        c.create_oval(self.p(cx - 3.8), self.p(cy - 3.8), self.p(cx + 3.8), self.p(cy + 3.8), fill=dot_color, outline="", tags="dyn")
        self._text(722, 47, view["pill"], self.font(9.8, YAHEI, "bold"), view["pill_text"], "w", tags="dyn")

    def _draw_settings(self, snap: EngineSnapshot) -> None:
        c = self.canvas
        # Volume slider
        vol = clamp(self.engine.volume, 0.0, 1.0)
        kx = self._slider_x1 + vol * (self._slider_x2 - self._slider_x1)
        cy = self._slider_cy
        hovered = self._hover == "volume" or self._dragging_volume
        self._rr(self._slider_x1, cy - 3.0, self._slider_x2, cy + 3.0, 3.0, fill="#2b2118", outline="", tags="dyn")
        if vol > 0.0:
            self._rr(self._slider_x1, cy - 3.0, max(self._slider_x1 + 3.0, kx), cy + 3.0, 3.0, fill="#d8aa55", outline="", tags="dyn")
        kr = 8.5
        if hovered:
            c.create_oval(self.p(kx - kr - 4), self.p(cy - kr - 4), self.p(kx + kr + 4), self.p(cy + kr + 4), outline="#8d6b37", width=max(1, self.p(1.0)), tags="dyn")
        c.create_oval(self.p(kx - kr), self.p(cy - kr), self.p(kx + kr), self.p(cy + kr), fill="#f7d98c" if hovered else "#e8c372", outline="#3a2915", width=max(1, self.p(1.3)), tags="dyn")
        c.create_oval(self.p(kx - kr * 0.42), self.p(cy - kr * 0.55), self.p(kx - kr * 0.02), self.p(cy - kr * 0.15), fill="#fff3ce", outline="", tags="dyn")
        self._text(846, cy, f"{int(round(vol * 100))}%", self.font(12.5, CONSOLAS, "bold"), "#f0d48a", "e", tags="dyn")

        self._draw_toggle(
            "silent", 398.0, 442.0, bool(self.engine.silent), "静默模式", 454.0, (512.0, "只监视，不出声")
        )
        self._draw_toggle(
            "autostart", 659.0, 703.0, bool(self.autostart), "随 Windows 启动", 715.0, None
        )

    def _draw_toggle(self, name: str, x1: float, x2: float, on: bool, label: str, label_x: float, sub: tuple[float, str] | None) -> None:
        c = self.canvas
        y1, y2 = 492.0, 516.0
        cy = 504.0
        hovered = self._hover == name
        pressed = self._pressed == name and hovered
        if on:
            fill = "#b88d43" if pressed else ("#d5a955" if hovered else "#c89b4b")
            outline = "#ffe2a1" if hovered else "#f1d28b"
            knob = "#19110a"
        else:
            fill = "#1d1611" if pressed else ("#2a2118" if hovered else "#241c15")
            outline = "#a58755" if hovered else "#5a4833"
            knob = "#ead4a3" if hovered else "#bda988"
        self._rr(x1, y1, x2, y2, 12.0, fill=fill, outline=outline, tags="dyn")
        kx = (x2 - 12.0) if on else (x1 + 12.0)
        c.create_oval(self.p(kx - 8.5), self.p(cy - 8.5), self.p(kx + 8.5), self.p(cy + 8.5), fill=knob, outline="", tags="dyn")
        if on:
            c.create_oval(self.p(kx - 5.2), self.p(cy - 6.8), self.p(kx - 2.0), self.p(cy - 3.6), fill="#4b361c", outline="", tags="dyn")
        label_color = ("#f7dfaa" if on else "#d7c5a5") if not hovered else "#fff0c8"
        self._text(label_x, cy, label, self.font(11, YAHEI, "bold"), label_color, "w", tags="dyn")
        if sub is not None:
            sub_x, sub_text = sub
            self._text(sub_x, cy + 0.5, sub_text, self.font(9.2, YAHEI, "normal"), "#958368", "w", tags="dyn")

    def _draw_footer(self, now: float) -> None:
        toast_active = False
        if self._toast is not None:
            if now < self._toast_until:
                toast_active = True
            else:
                self._toast = None
        if toast_active:
            color = "#f0b2a2" if self._toast_kind == "error" else "#f0d38a"
            self._text(32, 583, self._toast or "", self.font(9.5, YAHEI, "bold"), color, tags="dyn")
        else:
            self._text(32, 583, "只在本机侦测进程 · 不联网、不上传数据", self.font(9.5, YAHEI, "bold"), "#a49378", tags="dyn")
        self._text(32, 606, "侦测范围：python / pythonw / py / pyw（含版本号变体）", self.font(8.8, YAHEI, "normal"), "#7f6f59", tags="dyn")
        self._text(32, 638, "01001111 01001101 01001110 01001001 01010011 01010011 01001001 01000001 01001000  //  OMNISSIAH", self.font(7.0, CONSOLAS, "normal"), "#69563d", tags="dyn")

    def _draw_buttons(self, snap: EngineSnapshot) -> None:
        c = self.canvas
        # Primary action: audition/stop, or retry after an audio error.
        if snap.phase == "error":
            label = "重试音频"
            fill, hover_fill, press_fill = "#9b3b30", "#b74a3b", "#7f2d25"
            outline, hover_outline = "#e4a091", "#ffd0c1"
            text_color = "#fff0e6"
        else:
            label = "停止试听" if snap.audition else "试听圣歌"
            fill, hover_fill, press_fill = "#c89b4b", "#e0b65f", "#a7803c"
            outline, hover_outline = "#f2d388", "#ffe8ad"
            text_color = "#1c1209"

        style = {
            "audition": (fill, hover_fill, press_fill, outline, hover_outline, text_color),
            "hide": ("#1c1611", "#2a2118", "#15100d", "#5c4730", "#c9a04e", "#e3d1ae"),
            "exit": ("#1b1311", "#3c1a16", "#140e0c", "#5a332c", "#c86b5f", "#e0b0a8"),
        }
        labels = {"audition": label, "hide": "收起至托盘", "exit": "退出"}
        for name in ("audition", "hide", "exit"):
            x1, y1, x2, y2 = self._button_boxes[name]
            base_fill, hover_fill, press_fill, base_out, hover_out, base_text = style[name]
            hovered = self._hover == name
            pressed = self._pressed == name and hovered
            f = press_fill if pressed else (hover_fill if hovered else base_fill)
            o = hover_out if hovered else base_out
            t = "#fff5df" if (name == "exit" and hovered) else ("#fff6d8" if (name == "hide" and hovered) else base_text)
            # subtle drop shadow
            self._rr(x1 + 1.0, y1 + 3.0, x2 + 1.0, y2 + 3.0, 9.0, fill="#040303", outline="", tags="dyn")
            self._rr(x1, y1, x2, y2, 9.0, fill=f, outline=o, width=max(1, self.p(1.2)), tags="dyn")
            if name == "audition" and snap.phase != "error":
                # thin inner highlight along the top edge of the brass button
                self._line(x1 + 12, y1 + 5.0, x2 - 12, y1 + 5.0, "#ffe9af", 1.0, tags="dyn")
            cy = (y1 + y2) / 2.0 + (1.2 if pressed else 0.0)
            size = 12.2 if name == "audition" else 11.0
            self._text((x1 + x2) / 2.0, cy, labels[name], self.font(size, YAHEI, "bold"), t, "center", tags="dyn")
