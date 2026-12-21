"""Process-name matching and real-process discovery tests (lightweight)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest

from omnissiah.detector import (
    DetectorService,
    is_python_process_name,
    scan_python_processes,
)
from omnissiah.engine import PythonProcess


class NameMatchingTests(unittest.TestCase):
    def test_recognises_python_interpreters(self):
        for name in (
            "python.exe", "pythonw.exe", "PYTHON.EXE", "python3.exe",
            "python3.12.exe", "pythonw3.12.exe", "python312.exe",
            "py.exe", "pyw.exe", "py3.12.exe",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_python_process_name(name))

    def test_ignores_unrelated_or_app_bundled_names(self):
        for name in (
            "blender.exe", "code.exe", "pythonista.exe", "mypython.exe",
            "python-config.exe", "python-service.exe", "pip.exe", "notepad.exe",
            "python.txt", "", None,
        ):
            with self.subTest(name=name):
                self.assertFalse(is_python_process_name(name))


class ScanTests(unittest.TestCase):
    def test_finds_a_real_child_python_and_respects_exclusions(self):
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(15)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 5.0
            found = ()
            while time.monotonic() < deadline:
                found = scan_python_processes(exclude_pids={os.getpid()})
                if any(p.pid == child.pid for p in found):
                    break
                time.sleep(0.1)
            self.assertIn(child.pid, [p.pid for p in found])
            excluded = scan_python_processes(exclude_pids={os.getpid(), child.pid})
            self.assertNotIn(child.pid, [p.pid for p in excluded])
            self.assertNotIn(os.getpid(), [p.pid for p in found])
        finally:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)

    def test_detector_service_polls_in_background_and_stops(self):
        calls = []
        sample = (PythonProcess(123, "python.exe"),)

        def fake_scanner(exclude_pids=()):
            calls.append(exclude_pids)
            return sample

        svc = DetectorService(interval=0.05, exclude_pids=(7,), scanner=fake_scanner)
        svc.start()
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and svc.snapshot().last_scan is None:
                time.sleep(0.02)
            snap = svc.snapshot()
            self.assertEqual(snap.procs, sample)
            self.assertIsNotNone(snap.last_scan)
            self.assertIsNone(snap.error)
            self.assertTrue(calls)
            self.assertEqual(calls[0], (7,))
        finally:
            svc.stop()
            svc.join(timeout=3)
        self.assertFalse(svc.is_alive())

    def test_detector_service_survives_scanner_error(self):
        state = {"fail": True}

        def flaky_scanner(exclude_pids=()):
            if state["fail"]:
                raise RuntimeError("probe exploded")
            return (PythonProcess(55, "pythonw.exe"),)

        svc = DetectorService(interval=0.05, scanner=flaky_scanner)
        svc.start()
        try:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and svc.snapshot().last_scan is None:
                time.sleep(0.02)
            snap = svc.snapshot()
            self.assertEqual(snap.procs, ())
            self.assertIn("probe exploded", snap.error or "")
            state["fail"] = False
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not svc.snapshot().procs:
                time.sleep(0.02)
            snap = svc.snapshot()
            self.assertEqual(snap.procs, (PythonProcess(55, "pythonw.exe"),))
            self.assertIsNone(snap.error)
        finally:
            svc.stop()
            svc.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
