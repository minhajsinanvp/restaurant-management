"""Windows app logic without the tray / window (1.1.0): paths, start with Windows (Run key), one
copy only (named mutex), agent children that die with the app (Job Object), and removing the old
command-line build's Task Scheduler job. ``win_app.py`` is the tray + window glue on top; tests
cover this file with a fake registry. See print-agent.md § Windows app.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

APP_NAME = "MeelMate Print"
EXE_NAME = "MeelMatePrint.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MUTEX_NAME = "Local\\MeelMatePrint"
LEGACY_TASK = "MeelMatePrint"  # windows/cafe/Install & Start.bat (command-line build, ≤ 0.9)
CREATE_NO_WINDOW = 0x08000000
ERROR_ALREADY_EXISTS = 183


# --- paths ---------------------------------------------------------------------------------


def test_home() -> Path | None:
    """``MEELMATE_PRINT_HOME`` keeps a dev / test run away from the real install."""
    raw = os.environ.get("MEELMATE_PRINT_HOME", "").strip()
    return Path(raw).expanduser() if raw else None


def support_dir() -> Path:
    home = test_home()
    if home:
        return home
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


def config_path() -> Path:
    return support_dir() / "config.yaml"


def status_dir() -> Path:
    return support_dir() / "status"


def logs_dir() -> Path:
    return support_dir() / "logs"


def log_path() -> Path:
    return logs_dir() / "print-agent.log"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def agent_command(*args: str) -> list[str]:
    """The same exe runs the tray, each printer's agent and the helpers."""
    if is_frozen():
        return [sys.executable, *args]
    return [sys.executable, "-m", "meelmate_print", *args]


def package_root() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def page_path() -> Path:
    return Path(__file__).resolve().parent / "ui" / "printers.html"


# --- start with Windows (HKCU Run key) --------------------------------------------------------


def _winreg(reg: Any = None):
    if reg is not None:
        return reg
    import winreg

    return winreg


def run_command(executable: str) -> str:
    return f'"{executable}"'


def login_item_enabled(executable: str, reg: Any = None) -> bool:
    reg = _winreg(reg)
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _kind = reg.QueryValueEx(key, APP_NAME)
    except OSError:
        return False
    return str(value).strip().lower() == run_command(executable).lower()


def set_login_item(enabled: bool, executable: str, reg: Any = None) -> None:
    reg = _winreg(reg)
    with reg.CreateKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            reg.SetValueEx(key, APP_NAME, 0, reg.REG_SZ, run_command(executable))
        else:
            try:
                reg.DeleteValue(key, APP_NAME)
            except OSError:
                pass


# --- one copy only -----------------------------------------------------------------------------


def single_instance(kernel32: Any = None):
    """Hold a named mutex for the app's life; None when another copy holds it."""
    if kernel32 is None:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_error = ctypes.get_last_error
    else:
        get_error = kernel32.GetLastError
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle or get_error() == ERROR_ALREADY_EXISTS:
        return None
    return handle


# --- children die with the app (Job Object) ------------------------------------------------------


class JobObject:
    """Every agent child goes in one job with KILL_ON_JOB_CLOSE: when the tray app exits or
    crashes, Windows ends the children (``getppid`` can't tell them, unlike on the Mac)."""

    def __init__(self):
        self.handle = None
        try:
            import ctypes
            from ctypes import wintypes

            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.restype = wintypes.HANDLE
            k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            handle = k.CreateJobObjectW(None, None)

            class BASIC(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class EXTENDED(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", BASIC), ("IoInfo", IO),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info))  # ExtendedLimit
            self._k = k
            self.handle = handle
        except Exception:
            self.handle = None  # not Windows / denied: children still stop on Quit

    def assign(self, proc) -> None:
        if self.handle is None:
            return
        try:
            self._k.AssignProcessToJobObject(self.handle, int(proc._handle))
        except Exception:
            pass


def popen_factory(job: JobObject | None = None, popen: Callable[..., Any] = subprocess.Popen):
    """``Fleet`` popen: no console window, and in the job."""

    def start(cmd, **kw):
        kw.setdefault("creationflags", CREATE_NO_WINDOW)
        proc = popen(cmd, **kw)
        if job is not None:
            job.assign(proc)
        return proc

    return start


# --- old command-line build ----------------------------------------------------------------------


def remove_legacy_task(run: Callable[..., Any] = subprocess.run) -> bool:
    """The ≤ 0.9 command-line build started from a Task Scheduler job; the app replaces it."""
    try:
        found = run(["schtasks", "/Query", "/TN", LEGACY_TASK], capture_output=True,
                    creationflags=CREATE_NO_WINDOW, check=False)
        if found.returncode != 0:
            return False
        run(["schtasks", "/Delete", "/TN", LEGACY_TASK, "/F"], capture_output=True,
            creationflags=CREATE_NO_WINDOW, check=False)
        run(["taskkill", "/IM", "meelmate-print.exe", "/F"], capture_output=True,
            creationflags=CREATE_NO_WINDOW, check=False)
    except (OSError, ValueError):
        return False
    return True


# --- keep the PC awake (1.2.6) ---------------------------------------------------------------

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(kernel32: Any = None) -> bool:
    """Ask Windows not to sleep while the app runs (the screen may still turn off). Holds for
    the calling thread's life, so call it from the main thread. False when not Windows / failed."""
    if kernel32 is None:
        if sys.platform != "win32":
            return False
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.SetThreadExecutionState.restype = ctypes.c_uint32
            kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
        except Exception:
            return False
    try:
        return bool(kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
    except Exception:
        return False


def rotate_log(path: Path, max_bytes: int = 5 * 1024 * 1024) -> None:
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass
