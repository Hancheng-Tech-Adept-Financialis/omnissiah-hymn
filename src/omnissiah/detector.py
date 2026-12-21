"""Find running Python interpreters without touching the processes.

Uses the native Windows Toolhelp process snapshot through ctypes (no psutil in
the packaged app). The psutil-based implementation produced an incomplete
process list inside the frozen one-file executable.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import os
import re
import threading
import time
from typing import Callable, Iterable

from .engine import PythonProcess

log = logging.getLogger(__name__)

# python.exe, pythonw.exe, python3.exe, python3.12.exe, pythonw3.12.exe,
# py.exe, pyw.exe and close variants. Bundled apps such as blender.exe are not
# Python-named processes and are intentionally not counted.
_PY_NAME = re.compile(r"^(?:pythonw?|pyw?)(?:[0-9._-]*[0-9])?$")

if os.name == "nt":
    _TH32CS_SNAPPROCESS = 0x00000002
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _ERROR_NO_MORE_FILES = 18
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32FirstW.restype = wintypes.BOOL
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32NextW.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
else:  # pragma: no cover - this app targets Windows
    _k32 = None
    _PROCESSENTRY32W = None  # type: ignore[assignment,misc]


def is_python_process_name(name: str | None) -> bool:
    if not name:
        return False
    base = name.strip().lower()
    if base.endswith(".exe"):
        base = base[:-4]
    return bool(_PY_NAME.fullmatch(base))


def _list_windows_processes(debug: bool = False) -> list[tuple[int, str]]:
    if _k32 is None:
        raise OSError("Toolhelp process enumeration is only available on Windows")
    snap = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        raise OSError(err, f"CreateToolhelp32Snapshot failed: {err}")
    entries: list[tuple[int, str]] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        if not ok:
            err = ctypes.get_last_error()
            if err == _ERROR_NO_MORE_FILES:
                return entries
            raise OSError(err, f"Process32FirstW failed: {err}")
        while ok:
            entries.append((int(entry.th32ProcessID), str(entry.szExeFile)))
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
            if not ok:
                err = ctypes.get_last_error()
                if err != _ERROR_NO_MORE_FILES:
                    raise OSError(err, f"Process32NextW failed: {err}")
    finally:
        _k32.CloseHandle(snap)
    return entries


def scan_python_processes(exclude_pids: Iterable[int] = ()) -> tuple[PythonProcess, ...]:
    """Return named Python processes currently visible to this user."""
    excluded = {int(p) for p in exclude_pids}
    debug = os.environ.get("OMNISSIAH_HYMN_DEBUG_SCAN") == "1"
    entries = _list_windows_processes()
    found: list[PythonProcess] = []
    for pid, name in entries:
        if pid <= 0 or pid in excluded:
            continue
        if is_python_process_name(name):
            found.append(PythonProcess(pid=pid, name=name))
    found.sort(key=lambda p: p.pid)
    if debug:
        log.info("DEBUG scan total=%d excluded=%s seen=%s", len(entries), sorted(excluded), entries)
    return tuple(found)


@dataclass(frozen=True)
class DetectorSnapshot:
    procs: tuple[PythonProcess, ...] = ()
    last_scan: float | None = None
    error: str | None = None


class DetectorService(threading.Thread):
    """Background poller; snapshot() is safe to call from the UI thread."""

    def __init__(
        self,
        interval: float = 0.35,
        exclude_pids: Iterable[int] = (),
        scanner: Callable[..., tuple[PythonProcess, ...]] = scan_python_processes,
    ) -> None:
        super().__init__(name="omnissiah-detector", daemon=True)
        self.interval = max(0.05, float(interval))
        self._exclude = tuple(int(p) for p in exclude_pids)
        self._scanner = scanner
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._snapshot = DetectorSnapshot()
        self._logged_error: str | None = None
        self._logged_procs: tuple[tuple[int, str], ...] | None = None

    def run(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                procs = tuple(self._scanner(exclude_pids=self._exclude))
                snap = DetectorSnapshot(procs=procs, last_scan=started, error=None)
                signature = tuple((p.pid, p.name) for p in procs)
                if signature != self._logged_procs:
                    log.info("Python processes now visible: %s", signature)
                    self._logged_procs = signature
                if self._logged_error is not None:
                    log.info("process scan recovered after: %s", self._logged_error)
                    self._logged_error = None
            except Exception as exc:  # keep watching even after a scan failure
                snap = DetectorSnapshot(procs=(), last_scan=started, error=str(exc))
                message = f"{type(exc).__name__}: {exc}"
                if message != self._logged_error:
                    log.exception("process scan failed: %s", message)
                    self._logged_error = message
            with self._lock:
                self._snapshot = snap
            self._stop_event.wait(self.interval)

    def snapshot(self) -> DetectorSnapshot:
        with self._lock:
            return self._snapshot

    def stop(self) -> None:
        self._stop_event.set()


def own_pid() -> int:
    return os.getpid()
