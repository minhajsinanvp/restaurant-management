"""Windows printer (spooler) transport, 1.1.0: a printer added in Windows Settings → Printers &
scanners (vendor driver or the built-in "Generic / Text Only" driver on a USB port).

ESC/POS bytes go through the queue untouched (datatype ``RAW``; ``XPS_PASS`` for v4 / XPS
drivers that drop RAW). The spooler accepts a job even when the printer is off, so ``write``
watches the job until it leaves the queue (printed) or reports an error; an error, a paused
printer or ``timeout`` without finishing **deletes the job** (it must never print late, or twice
after a Retry) and raises. See print-agent.md § Windows app; the Mac twin is cups_transport.
"""
from __future__ import annotations

import time
from typing import Any, Callable

# winspool.h
JOB_STATUS_PAUSED = 0x1
JOB_STATUS_ERROR = 0x2
JOB_STATUS_DELETING = 0x4
JOB_STATUS_OFFLINE = 0x20
JOB_STATUS_PAPEROUT = 0x40
JOB_STATUS_PRINTED = 0x80
JOB_STATUS_DELETED = 0x100
JOB_STATUS_BLOCKED_DEVQ = 0x200
JOB_STATUS_USER_INTERVENTION = 0x400
JOB_STATUS_COMPLETE = 0x1000
JOB_CONTROL_DELETE = 5
PRINTER_STATUS_PAUSED = 0x1
PRINTER_STATUS_ERROR = 0x2
PRINTER_STATUS_PAPER_OUT = 0x10
PRINTER_STATUS_OFFLINE = 0x80
PRINTER_STATUS_NOT_AVAILABLE = 0x1000
PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x400
PRINTER_ENUM_LOCAL = 0x2
PRINTER_ENUM_CONNECTIONS = 0x4

_JOB_PROBLEMS = (
    (JOB_STATUS_PAPEROUT, "is out of paper"),
    (JOB_STATUS_OFFLINE, "is off or not connected"),
    (JOB_STATUS_BLOCKED_DEVQ, "can't take the slip"),
    (JOB_STATUS_USER_INTERVENTION, "needs attention (cover open or paper out?)"),
    (JOB_STATUS_ERROR, "reported an error"),
    (JOB_STATUS_PAUSED, "has the slip paused"),
)
_PRINTER_PROBLEMS = (
    (PRINTER_STATUS_PAUSED, "is paused in Windows"),
    (PRINTER_STATUS_OFFLINE, "is off or not connected"),
    (PRINTER_STATUS_NOT_AVAILABLE, "is not available"),
    (PRINTER_STATUS_PAPER_OUT, "is out of paper"),
    (PRINTER_STATUS_ERROR, "reported an error"),
)


class WinSpoolerTransportError(RuntimeError):
    pass


def _win32print():
    try:
        import win32print  # pywin32
    except ImportError as exc:
        raise WinSpoolerTransportError("Windows printers need pywin32 (Windows only)") from exc
    return win32print


def printer_state(name: str, wp: Any = None) -> tuple[bool, str]:
    """(usable, detail) from the printer's status: paused / offline / error / "Use printer
    offline" → not usable, with why."""
    wp = wp or _win32print()
    try:
        handle = wp.OpenPrinter(name)
    except Exception:
        return False, f"Windows printer {name!r} not found. Add it in Windows Settings → Printers & scanners."
    try:
        info = wp.GetPrinter(handle, 2) or {}
    except Exception as exc:
        return False, f"Windows printer {name}: {exc}"
    finally:
        wp.ClosePrinter(handle)
    status = int(info.get("Status") or 0)
    if int(info.get("Attributes") or 0) & PRINTER_ATTRIBUTE_WORK_OFFLINE:
        return False, f"Windows printer {name} is set to Use printer offline."
    for bit, why in _PRINTER_PROBLEMS:
        if status & bit:
            return False, f"Windows printer {name} {why}."
    return True, f"Windows printer {name}"


class WinSpoolerTransport:
    mode = "windows"

    def __init__(
        self,
        printer: str,
        *,
        timeout: float = 20.0,
        datatype: str = "RAW",
        wp: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.printer = (printer or "").strip()
        if not self.printer:
            raise WinSpoolerTransportError("No Windows printer chosen (windows.printer is empty)")
        self.timeout = float(timeout)
        self.datatype = (datatype or "RAW").upper()
        self._wp = wp
        self.sleep = sleep
        self.clock = clock

    @property
    def wp(self):
        if self._wp is None:
            self._wp = _win32print()
        return self._wp

    def open(self) -> None:
        ok, detail = printer_state(self.printer, self.wp)
        if not ok:
            raise WinSpoolerTransportError(detail)

    def probe(self) -> tuple[bool, str]:
        return printer_state(self.printer, self.wp)

    def close(self) -> None:
        return

    def _start(self, handle) -> int:
        """StartDocPrinter with RAW; a driver that refuses RAW (v4 / XPS) gets XPS_PASS."""
        types = [self.datatype] + [t for t in ("RAW", "XPS_PASS") if t != self.datatype]
        last: Exception | None = None
        for datatype in types:
            try:
                job = self.wp.StartDocPrinter(handle, 1, ("MeelMate", None, datatype))
            except Exception as exc:
                last = exc
                continue
            self.datatype = datatype
            return int(job)
        raise WinSpoolerTransportError(f"Windows printer {self.printer} refused the slip: {last}")

    def write(self, data: bytes) -> int:
        wp = self.wp
        try:
            handle = wp.OpenPrinter(self.printer)
        except Exception as exc:
            raise WinSpoolerTransportError(f"Windows printer {self.printer!r} not found: {exc}") from exc
        try:
            job = self._start(handle)
            try:
                wp.StartPagePrinter(handle)
                wp.WritePrinter(handle, data)
                wp.EndPagePrinter(handle)
            finally:
                wp.EndDocPrinter(handle)
            self._wait(handle, job)
        finally:
            wp.ClosePrinter(handle)
        return len(data)

    def _delete(self, handle, job: int) -> None:
        try:
            self.wp.SetJob(handle, job, 0, None, JOB_CONTROL_DELETE)
        except Exception:
            pass

    def _wait(self, handle, job: int) -> None:
        deadline = self.clock() + self.timeout
        while True:
            try:
                info = self.wp.GetJob(handle, job, 1) or {}
            except Exception:
                return  # gone from the queue: printed (Windows drops finished jobs)
            status = int(info.get("Status") or 0)
            if status & (JOB_STATUS_PRINTED | JOB_STATUS_COMPLETE):
                return
            if status & (JOB_STATUS_DELETING | JOB_STATUS_DELETED):
                raise WinSpoolerTransportError(f"Windows printer {self.printer}: the slip was deleted from the queue.")
            for bit, why in _JOB_PROBLEMS:
                if status & bit:
                    self._delete(handle, job)
                    raise WinSpoolerTransportError(
                        f"Windows printer {self.printer} {why}. The slip was cancelled so it can't print late."
                    )
            ok, detail = printer_state(self.printer, self.wp)
            if not ok:
                self._delete(handle, job)
                raise WinSpoolerTransportError(f"{detail} The slip was cancelled so it can't print late.")
            if self.clock() >= deadline:
                self._delete(handle, job)
                raise WinSpoolerTransportError(
                    f"Windows printer {self.printer} did not print within {int(self.timeout)} s "
                    "(is it on?). The slip was cancelled so it can't print late."
                )
            self.sleep(0.5)


def list_printers(wp: Any = None) -> list[dict[str, Any]]:
    """Printers in Windows Settings as Add-printer choices (``kind: system``). Receipt-looking
    ones first; PDF / XPS / OneNote / Fax writers are left out."""
    import re

    try:
        wp = wp or _win32print()
        rows = wp.EnumPrinters(PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS, None, 2) or []
    except Exception:
        return []
    skip = re.compile(r"pdf|xps|onenote|fax|send to|microsoft print", re.I)
    receipt = re.compile(r"pos|receipt|thermal|tm-|xp-|rp\d|58|80|generic / text|epson tm|rongta|tvs|hoin", re.I)
    out = []
    for row in rows:
        name = str(row.get("pPrinterName") or "")
        if not name or skip.search(name) or skip.search(str(row.get("pDriverName") or "")):
            continue
        driver = str(row.get("pDriverName") or "")
        port = str(row.get("pPortName") or "")
        out.append({
            "kind": "system",
            "key": f"win:{name}",
            "label": name,
            "detail": "Windows printer · " + " · ".join(x for x in (driver, port) if x),
            "likely": bool(receipt.search(f"{name} {driver}")) or port.upper().startswith(("USB", "COM")),
            "choice": {"transport": "windows", "windows": {"printer": name, "timeout": 20.0}},
        })
    out.sort(key=lambda d: (not d["likely"], d["label"].lower()))
    return out
