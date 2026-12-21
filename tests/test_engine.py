"""Deterministic tests for the playback state machine (no real audio/GUI)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from omnissiah.audio import AudioError
from omnissiah.engine import FADE_OUT_S, HYMN_DURATION_S, HymnEngine, PythonProcess


class FakeDetector:
    def __init__(self) -> None:
        self.procs: tuple[PythonProcess, ...] = ()

    def snapshot(self):
        return SimpleNamespace(procs=self.procs, last_scan=1.0, error=None)


class FakePlayer:
    def __init__(self) -> None:
        self.duration_s = HYMN_DURATION_S
        self.busy = False
        self.volume = 0.0
        self.volumes: list[float] = []
        self.positions: list[float] = []
        self.plays = 0
        self.attempts = 0
        self.stops = 0
        self.closed = False
        self.fail_next = 0
        self.pos = 0.0

    def play(self, volume: float) -> None:
        self.attempts += 1
        if self.fail_next > 0:
            self.fail_next -= 1
            raise AudioError("测试用：声卡拒绝合作")
        self.busy = True
        self.plays += 1
        self.pos = 0.0
        self.volumes.clear()
        self.positions.clear()
        self.set_volume(volume)

    def stop(self) -> None:
        self.busy = False
        self.stops += 1

    def set_volume(self, volume: float) -> None:
        self.volume = volume
        self.volumes.append(volume)

    def is_busy(self) -> bool:
        return self.busy

    def position_s(self) -> float:
        return self.pos if self.busy else -1.0

    def close(self) -> None:
        self.busy = False
        self.closed = True

    def advance(self, seconds: float) -> None:
        if self.busy:
            self.pos += seconds
            if self.pos >= self.duration_s:
                self.pos = self.duration_s
                self.busy = False


def proc(pid: int = 4321, name: str = "python.exe") -> PythonProcess:
    return PythonProcess(pid=pid, name=name)


class HymnEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.detector = FakeDetector()
        self.player = FakePlayer()
        self.engine = HymnEngine(self.detector, self.player, volume=0.60)
        self.t = 0.0

    def tick(self, dt: float = 0.1):
        self.player.advance(dt)
        self.t += dt
        return self.engine.tick(self.t)

    def start_playing(self):
        self.detector.procs = (proc(),)
        s = self.tick(0.1)  # first tick starts playback immediately, fade at zero
        self.assertEqual(s.phase, "playing")
        s = self.tick(0.5)  # fade in to full
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        return s

    def test_01_idle_does_nothing(self):
        s = self.tick(0.1)
        s = self.tick(1.0)
        self.assertEqual(s.phase, "idle")
        self.assertFalse(s.detected)
        self.assertEqual(self.player.attempts, 0)
        self.assertFalse(self.player.busy)
        self.assertEqual(s.position_s, 0.0)

    def test_02_python_starts_immediately_then_fades_and_stops(self):
        s = self.tick(0.1)
        self.assertEqual(s.phase, "idle")
        self.detector.procs = (proc(),)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertTrue(s.detected)
        self.assertEqual((len(s.procs), s.procs[0].pid), (1, 4321))
        self.assertEqual(self.player.plays, 1)
        self.assertEqual(self.player.attempts, 1)
        # The start is immediate and the first tick already begins the gentle fade-in.
        self.assertGreater(s.fade, 0.0)
        self.assertLess(s.fade, 0.5)
        self.assertAlmostEqual(self.player.volume, 0.60 * s.fade, places=3)
        s = self.tick(0.5)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        self.assertAlmostEqual(s.volume, 0.60)
        self.assertAlmostEqual(self.player.volume, 0.60, places=3)
        # Python went away: immediate fade-out, then reset.
        self.detector.procs = ()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "fading")
        self.assertFalse(s.detected)
        self.assertTrue(self.player.busy)
        self.assertLess(self.player.volume, 0.60)
        fade_at_start = s.fade
        s = self.tick(0.5)
        self.assertEqual(s.phase, "fading")
        self.assertLess(s.fade, fade_at_start)
        s = self.tick(0.5)
        s = self.tick(0.5)
        self.assertEqual(s.phase, "idle")
        self.assertFalse(self.player.busy)
        self.assertEqual(self.player.plays, 1)
        self.assertGreaterEqual(self.player.stops, 1)
        self.assertEqual(self.player.volume, 0.0)
        self.assertEqual(s.position_s, 0.0)

    def test_03_track_loops_while_python_stays(self):
        self.start_playing()
        self.player.pos = self.player.duration_s
        self.player.busy = False
        s = self.tick(0.05)
        self.assertEqual(s.phase, "playing")
        self.assertEqual(self.player.plays, 2)
        self.assertTrue(self.player.busy)
        self.assertEqual(s.fade, 0.0)
        s = self.tick(0.5)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        self.assertAlmostEqual(self.player.volume, 0.60, places=3)

    def test_04_python_returning_during_fade_resumes_without_restart(self):
        self.start_playing()
        self.detector.procs = ()
        s = self.tick(0.2)
        self.assertEqual(s.phase, "fading")
        mid_fade = s.fade
        self.detector.procs = (proc(99, "pythonw.exe"),)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertEqual(self.player.plays, 1)
        self.assertTrue(self.player.busy)
        self.assertGreater(s.fade, mid_fade)
        s = self.tick(0.5)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        self.assertAlmostEqual(self.player.volume, 0.60, places=3)

    def test_05_silent_mode_suppresses_and_fades_existing_playback(self):
        self.detector.procs = (proc(),)
        self.engine.set_silent(True)
        s = self.tick(0.1)
        s = self.tick(0.5)
        self.assertEqual(s.phase, "idle")
        self.assertTrue(s.detected)
        self.assertTrue(s.silent)
        self.assertEqual(self.player.attempts, 0)
        # Turning silent off wakes the hymn.
        self.engine.set_silent(False)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertEqual(self.player.plays, 1)
        s = self.tick(0.5)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        # Turning it on again fades out without losing detection.
        self.engine.set_silent(True)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "fading")
        self.assertTrue(s.detected)
        for _ in range(4):
            s = self.tick(0.5)
        self.assertEqual(s.phase, "idle")
        self.assertTrue(s.detected)
        self.assertFalse(self.player.busy)
        self.assertEqual(self.player.plays, 1)

    def test_06_manual_audition_then_handoff_to_python(self):
        self.assertEqual(self.tick(0.1).phase, "idle")
        self.assertTrue(self.engine.toggle_audition())
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertTrue(s.audition)
        self.assertFalse(s.detected)
        self.assertEqual(self.player.plays, 1)
        s = self.tick(0.5)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        # Python appears while auditioning: same continuous playback.
        self.detector.procs = (proc(),)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertEqual(self.player.plays, 1)
        # Stop auditioning while Python is present: automatic mode keeps playing.
        self.assertFalse(self.engine.toggle_audition())
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertFalse(s.audition)
        self.assertEqual(self.player.plays, 1)
        self.assertAlmostEqual(s.fade, 1.0, places=3)
        # Python leaves: now it fades and stops.
        self.detector.procs = ()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "fading")
        for _ in range(4):
            s = self.tick(0.5)
        self.assertEqual(s.phase, "idle")
        self.assertFalse(self.player.busy)
        self.assertEqual(self.player.plays, 1)

    def test_07_manual_audition_works_while_silent_watch_is_on(self):
        self.detector.procs = (proc(),)
        self.engine.set_silent(True)
        self.tick(0.1)
        self.assertEqual(self.engine.snapshot().phase, "idle")
        self.engine.toggle_audition()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertTrue(s.audition and s.silent and s.detected)
        self.engine.toggle_audition()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "fading")
        for _ in range(4):
            s = self.tick(0.5)
        self.assertEqual(s.phase, "idle")
        self.assertTrue(s.detected and s.silent)
        self.assertFalse(self.player.busy)

    def test_08_audio_error_is_shown_not_hammered_and_can_be_retried(self):
        self.player.fail_next = 1
        self.detector.procs = (proc(),)
        s = self.tick(0.1)
        self.assertEqual(s.phase, "error")
        self.assertIn("声卡拒绝合作", s.error or "")
        self.assertEqual(self.player.attempts, 1)
        s = self.tick(0.5)
        s = self.tick(0.5)
        self.assertEqual(s.phase, "error")
        self.assertEqual(self.player.attempts, 1)  # no hot retry loop
        self.assertTrue(s.detected)
        self.engine.retry_audio()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "playing")
        self.assertIsNone(s.error)
        self.assertEqual(self.player.attempts, 2)
        self.assertEqual(self.player.plays, 1)
        s = self.tick(0.5)
        self.assertAlmostEqual(self.player.volume, 0.60, places=3)

    def test_09_error_clears_when_reason_to_play_disappears(self):
        self.player.fail_next = 1
        self.detector.procs = (proc(),)
        self.assertEqual(self.tick(0.1).phase, "error")
        self.detector.procs = ()
        s = self.tick(0.1)
        self.assertEqual(s.phase, "idle")
        self.assertIsNone(s.error)
        self.assertFalse(s.detected)

    def test_10_volume_changes_are_clamped_and_applied(self):
        self.start_playing()
        self.engine.set_volume(2.5)
        self.assertEqual(self.engine.volume, 1.0)
        self.tick(0.05)
        self.assertAlmostEqual(self.player.volume, 1.0, places=3)
        self.engine.set_volume(0.25)
        self.tick(0.05)
        self.assertAlmostEqual(self.player.volume, 0.25, places=3)
        self.engine.set_volume(-3)
        self.assertEqual(self.engine.volume, 0.0)
        self.tick(0.05)
        self.assertEqual(self.player.volume, 0.0)
        self.assertTrue(self.player.busy)  # zero volume is still playing
        self.engine.set_volume(0.8)
        self.tick(0.05)
        self.assertAlmostEqual(self.player.volume, 0.8, places=3)

    def test_11_progress_falls_back_to_elapsed_when_backend_reports_minus_one(self):
        self.start_playing()
        self.player.position_s = lambda: -1.0  # type: ignore[assignment]
        s = self.tick(0.5)
        self.assertGreater(s.position_s, 0.4)
        self.assertLessEqual(s.position_s, s.duration_s)

    def test_12_shutdown_stops_and_is_idempotent(self):
        self.start_playing()
        self.engine.shutdown()
        self.engine.shutdown()
        self.assertFalse(self.player.busy)
        self.assertTrue(self.player.closed)
        self.assertEqual(self.engine.tick(self.t + 1.0).phase, "idle")
        self.assertFalse(self.player.busy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
