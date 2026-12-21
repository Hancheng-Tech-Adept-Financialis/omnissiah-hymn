"""Pure playback state machine for the Omnissiah Hymn watcher.

The engine owns no threads and no Tk objects. Call ``tick(now)`` regularly from
one thread; it reads the detector snapshot, drives the audio player, and returns
a snapshot for the UI. This makes every transition deterministic and testable.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import time
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)

HYMN_DURATION_S = 193.074  # measured from assets/hymn.ogg
FADE_IN_S = 0.45
FADE_OUT_S = 1.40


@dataclass(frozen=True)
class PythonProcess:
    pid: int
    name: str


@dataclass(frozen=True)
class EngineSnapshot:
    phase: str  # idle | playing | fading | error
    detected: bool
    procs: tuple[PythonProcess, ...]
    silent: bool
    audition: bool
    volume: float
    position_s: float
    duration_s: float
    error: str | None
    fade: float


class DetectorLike(Protocol):
    def snapshot(self) -> Any: ...


class PlayerLike(Protocol):
    duration_s: float

    def play(self, volume: float) -> None: ...
    def stop(self) -> None: ...
    def set_volume(self, volume: float) -> None: ...
    def is_busy(self) -> bool: ...
    def position_s(self) -> float: ...
    def close(self) -> None: ...


def clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


class HymnEngine:
    """Rules: play (looping) while Python is present and not silent, or while auditioning.

    * Starting is immediate on the next tick; the volume ramps up smoothly.
    * When the reason to play disappears, the track fades out, then stops/resets.
    * If Python returns during the fade, playback simply fades back in.
    * A track that reaches its end while wanted is restarted from its beginning.
    * Audio failures enter ``error`` without stopping detection; retry_audio() asks
      the next tick to try again.
    """

    def __init__(
        self,
        detector: DetectorLike,
        player: PlayerLike,
        *,
        silent: bool = False,
        volume: float = 0.60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.detector = detector
        self.player = player
        self.clock = clock
        self.silent = bool(silent)
        self.volume = clamp(float(volume), 0.0, 1.0)
        self.audition = False
        self._phase = "idle"
        self._error: str | None = None
        self._fade = 0.0
        self._last_tick: float | None = None
        self._procs: tuple[PythonProcess, ...] = ()
        self._last_scan: float | None = None
        self._position_fallback = 0.0
        self._last_applied_volume = -1.0
        self._closed = False

    # ------------------------------------------------------------------ controls
    def set_silent(self, silent: bool) -> None:
        self.silent = bool(silent)

    def set_volume(self, volume: float) -> None:
        self.volume = clamp(float(volume), 0.0, 1.0)

    def toggle_audition(self) -> bool:
        self.audition = not self.audition
        if self.audition and self._phase == "error":
            # Asking for a hymn again is also a retry.
            self.retry_audio()
        return self.audition

    def retry_audio(self) -> None:
        if self._phase == "error":
            self._error = None
            self._phase = "idle"
            self._fade = 0.0
            self._last_applied_volume = -1.0

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.player.stop()
        except Exception:  # pragma: no cover - best effort on shutdown
            log.exception("player.stop() failed during shutdown")
        try:
            self.player.close()
        except Exception:  # pragma: no cover
            log.exception("player.close() failed during shutdown")
        self._phase = "idle"
        self._fade = 0.0

    # --------------------------------------------------------------------- tick
    def _read_detector(self, now: float) -> None:
        snap = self.detector.snapshot()
        procs = getattr(snap, "procs", snap if isinstance(snap, (tuple, list)) else ())
        last_scan = getattr(snap, "last_scan", None)
        normalised = []
        for p in procs:
            if isinstance(p, PythonProcess):
                normalised.append(p)
            elif isinstance(p, dict):
                normalised.append(PythonProcess(int(p.get("pid", 0)), str(p.get("name", "python"))))
            else:
                normalised.append(PythonProcess(int(getattr(p, "pid", 0)), str(getattr(p, "name", "python"))))
        self._procs = tuple(sorted(normalised, key=lambda p: p.pid))
        if last_scan is not None:
            self._last_scan = last_scan

    def tick(self, now: float | None = None) -> EngineSnapshot:
        if now is None:
            now = self.clock()
        if self._last_tick is None:
            dt = 0.0
        else:
            dt = clamp(now - self._last_tick, 0.0, 0.50)
        self._last_tick = now
        if self._closed:
            return self.snapshot(now)

        self._read_detector(now)
        detected = bool(self._procs)
        want = (detected and not self.silent) or self.audition

        if self._phase == "error":
            if not want:
                self._phase = "idle"
                self._error = None
                self._fade = 0.0
            return self.snapshot(now)

        if want:
            if self._phase == "idle":
                if not self._try_start():
                    return self.snapshot(now)
                self._fade = 0.0
                self._phase = "playing"
            elif self._phase == "fading":
                self._phase = "playing"

            if self._phase == "playing":
                # Restart a finished track while it is still wanted. pygame reports
                # busy immediately after play(); fakes in tests do the same.
                busy = False
                try:
                    busy = bool(self.player.is_busy())
                except Exception as exc:  # player error -> surface as error state
                    self._enter_error(exc)
                    return self.snapshot(now)
                if not busy:
                    if not self._try_start():
                        return self.snapshot(now)
                    self._fade = 0.0
                else:
                    self._fade = min(1.0, self._fade + (dt / FADE_IN_S if FADE_IN_S > 0 else 1.0))
                self._apply_volume()
                self._position_fallback = min(self.duration_s, self._position_fallback + dt)
        else:
            if self._phase == "playing":
                self._phase = "fading"
            if self._phase == "fading":
                try:
                    busy = bool(self.player.is_busy())
                except Exception:
                    busy = False
                self._fade = max(0.0, self._fade - (dt / FADE_OUT_S if FADE_OUT_S > 0 else 1.0))
                if self._fade <= 0.0 or not busy:
                    self._stop_player()
                    self._phase = "idle"
                    self._fade = 0.0
                else:
                    self._apply_volume()
        return self.snapshot(now)

    # ------------------------------------------------------------------ helpers
    def _try_start(self) -> bool:
        try:
            self.player.set_volume(0.0)
            self.player.play(0.0)
        except Exception as exc:
            self._enter_error(exc)
            return False
        self._last_applied_volume = 0.0
        self._position_fallback = 0.0
        self._error = None
        return True

    def _enter_error(self, exc: Exception) -> None:
        text = str(exc).strip() or exc.__class__.__name__
        self._phase = "error"
        self._error = text
        self._fade = 0.0
        self._last_applied_volume = -1.0
        log.error("audio playback failed: %s", text)
        try:
            self.player.stop()
        except Exception:
            pass

    def _stop_player(self) -> None:
        try:
            self.player.stop()
        except Exception:
            log.exception("player.stop() failed")
        try:
            self.player.set_volume(0.0)
        except Exception:
            log.exception("player.set_volume(0) failed after stop")
        self._last_applied_volume = -1.0
        self._position_fallback = 0.0

    def _apply_volume(self) -> None:
        effective = round(clamp(self.volume * self._fade, 0.0, 1.0), 4)
        # Avoid flooding the backend every 60 ms when nothing changed.
        if effective == self._last_applied_volume:
            return
        try:
            self.player.set_volume(effective)
            self._last_applied_volume = effective
        except Exception as exc:
            self._enter_error(exc)

    def _current_position(self) -> float:
        if self._phase not in ("playing", "fading"):
            return 0.0
        try:
            pos = float(self.player.position_s())
        except Exception:
            pos = -1.0
        if pos < 0.0:
            pos = self._position_fallback
        return clamp(pos, 0.0, self.duration_s)

    @property
    def duration_s(self) -> float:
        try:
            value = float(self.player.duration_s)
        except Exception:
            value = 0.0
        return value if value > 0.0 else HYMN_DURATION_S

    def snapshot(self, now: float | None = None) -> EngineSnapshot:
        pos = self._current_position()
        return EngineSnapshot(
            phase=self._phase,
            detected=bool(self._procs),
            procs=self._procs,
            silent=self.silent,
            audition=self.audition,
            volume=self.volume,
            position_s=pos,
            duration_s=self.duration_s,
            error=self._error,
            fade=self._fade,
        )
