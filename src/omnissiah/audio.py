"""Pygame audio backend. Sound is only initialised on first playback attempt."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from .engine import HYMN_DURATION_S, clamp

log = logging.getLogger(__name__)


class AudioError(RuntimeError):
    pass


class PygamePlayer:
    duration_s = HYMN_DURATION_S

    def __init__(self, hymn_path: str | os.PathLike[str]) -> None:
        self.hymn_path = str(Path(hymn_path))
        self._pygame = None
        self._mixer_ready = False
        self._loaded = False

    def _ensure_pygame(self):
        if self._pygame is None:
            os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
            import pygame  # imported lazily so the window opens even if audio fails
            self._pygame = pygame
        return self._pygame

    def _ensure_ready(self) -> None:
        pg = self._ensure_pygame()
        if not self._mixer_ready:
            try:
                if not pg.mixer.get_init():
                    pg.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
                self._mixer_ready = True
            except Exception as exc:
                try:
                    pg.mixer.quit()
                except Exception:
                    pass
                raise AudioError(f"无法初始化声卡：{exc}") from exc
        if not self._loaded:
            try:
                pg.mixer.music.load(self.hymn_path)
                self._loaded = True
            except Exception as exc:
                raise AudioError(f"无法载入圣歌音频：{exc}") from exc

    def play(self, volume: float) -> None:
        self._ensure_ready()
        pg = self._pygame
        try:
            pg.mixer.music.set_volume(clamp(float(volume), 0.0, 1.0))
            pg.mixer.music.play(loops=0, start=0.0)
        except Exception as exc:
            raise AudioError(f"无法播放圣歌：{exc}") from exc

    def stop(self) -> None:
        if self._pygame is not None and self._mixer_ready:
            try:
                self._pygame.mixer.music.stop()
            except Exception:
                log.exception("music.stop() failed")

    def set_volume(self, volume: float) -> None:
        if self._pygame is not None and self._mixer_ready:
            self._pygame.mixer.music.set_volume(clamp(float(volume), 0.0, 1.0))

    def is_busy(self) -> bool:
        if self._pygame is None or not self._mixer_ready:
            return False
        try:
            return bool(self._pygame.mixer.music.get_busy())
        except Exception:
            return False

    def position_s(self) -> float:
        if self._pygame is None or not self._mixer_ready:
            return -1.0
        try:
            pos_ms = self._pygame.mixer.music.get_pos()
        except Exception:
            return -1.0
        if pos_ms is None or pos_ms < 0:
            return -1.0
        return pos_ms / 1000.0

    def close(self) -> None:
        pg = self._pygame
        if pg is None:
            return
        try:
            if self._mixer_ready:
                pg.mixer.music.stop()
        except Exception:
            pass
        try:
            if self._mixer_ready:
                pg.mixer.quit()
        except Exception:
            pass
        self._mixer_ready = False
        self._loaded = False
