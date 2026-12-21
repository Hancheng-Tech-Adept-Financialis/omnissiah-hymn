"""Small Windows integration helpers: DPI, startup entry and single instance."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
from pathlib import Path
import sys
import threading

from . import APP_NAME

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "OmnissiahHymn"
_MUTEX_NAME = "Local\\OmnissiahHymn.SingleInstance.v1"
_EVENT_NAME = "Local\\OmnissiahHymn.ShowWindow.v1"
_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002


def enable_dpi_awareness() -> None:
    """Use real pixels so the interface stays crisp on scaled displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def resource_path(relative: str) -> Path:
    """Path to a bundled asset both in source checkout and PyInstaller one-file."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parents[2] / relative


# --------------------------------------------------------------------- autostart
def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    entry = Path(__file__).resolve().parents[2] / "main.py"
    return f'"{sys.executable}" "{entry}" --minimized'


def is_autostart_enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, RUN_VALUE)
            return bool(str(value).strip())
    except FileNotFoundError:
        return False
    except OSError as exc:
        log.warning("cannot read startup entry: %s", exc)
        return False


def set_autostart(enabled: bool) -> None:
    """Create or remove only HKCU\\...\\Run\\OmnissiahHymn."""
    import winreg

    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_VALUE)
        except FileNotFoundError:
            pass


# --------------------------------------------------------------- single instance
if os.name == "nt":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateMutexW.restype = wintypes.HANDLE
    _k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateEventW.restype = wintypes.HANDLE
    _k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenEventW.restype = wintypes.HANDLE
    _k32.SetEvent.argtypes = [wintypes.HANDLE]
    _k32.SetEvent.restype = wintypes.BOOL
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
else:  # pragma: no cover - this app targets Windows
    _k32 = None


class SingleInstance:
    """Named mutex plus a named event that asks the first instance to show itself."""

    def __init__(self) -> None:
        self.already_running = False
        self._mutex = None
        self._event = None
        self._closed = False
        if _k32 is None:
            return
        handle = _k32.CreateMutexW(None, False, _MUTEX_NAME)
        err = ctypes.get_last_error()
        if not handle:
            log.warning("CreateMutexW failed: %s", err)
            return
        if err == _ERROR_ALREADY_EXISTS:
            self.already_running = True
            ev = _k32.OpenEventW(_EVENT_MODIFY_STATE, False, _EVENT_NAME)
            if ev:
                try:
                    _k32.SetEvent(ev)
                finally:
                    _k32.CloseHandle(ev)
            _k32.CloseHandle(handle)
            return
        self._mutex = handle
        self._event = _k32.CreateEventW(None, False, False, _EVENT_NAME)
        if not self._event:
            log.warning("CreateEventW failed: %s", ctypes.get_last_error())

    def watch_show_requests(self, on_show) -> None:
        event = self._event

        def wait_loop() -> None:
            if not event or _k32 is None:
                return
            while not self._closed:
                rc = _k32.WaitForSingleObject(event, 0xFFFFFFFF)
                if self._closed or rc != 0:
                    break
                try:
                    on_show()
                except Exception:
                    log.exception("show-request callback failed")

        threading.Thread(target=wait_loop, name="omnissiah-show-requests", daemon=True).start()

    def close(self) -> None:
        self._closed = True
        if _k32 is None:
            return
        for attr in ("_event", "_mutex"):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    _k32.CloseHandle(handle)
                except Exception:
                    pass
                setattr(self, attr, None)
