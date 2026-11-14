"""Direct USB on Windows (1.1.0): write to a USB receipt printer through Windows' own printer-class
driver (usbprint.sys), with nothing to install (no Zadig / WinUSB, the Windows printer queue
keeps working). Config is the same ``usb: {vendor_id, product_id}`` as on the Mac.

Devices are the ``GUID_DEVINTERFACE_USBPRINT`` interfaces (SetupAPI); the device path holds
``vid_XXXX&pid_YYYY``. A write is ``CreateFile`` + ``WriteFile`` + ``CloseHandle``. The printer's
IEEE 1284 id (``IOCTL_USBPRINT_GET_1284_ID``) gives its make and model for the Add-printer list.
See print-agent.md § Windows app.

1.2.6 (print-agent.md § Freeze-proof USB + log upload): the handle is opened OVERLAPPED and every
WriteFile / DeviceIoControl waits at most a time limit (``usb.write_timeout``, 10 s per chunk).
A printer that stops taking data (paper out, cover open, half-dead USB) used to block WriteFile
for ever and freeze the whole agent (mazak, 9 Nov: 28 bills lost). Now the write is cancelled
(CancelIoEx) and the job fails with a clear message; cancelled data is never sent again.
``probe()`` also reads the LPT status byte (``IOCTL_USBPRINT_GET_LPT_STATUS``) and reports
"Paper out?" as a warning only: the printer stays online (cheap printers report it wrong).
"""
from __future__ import annotations

import re
from typing import Any

GUID_USBPRINT = "{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"
IOCTL_USBPRINT_GET_1284_ID = 0x220034
IOCTL_USBPRINT_GET_LPT_STATUS = 0x220030
DEFAULT_WRITE_TIMEOUT = 10.0  # seconds per chunk (config ``usb.write_timeout``)
IOCTL_TIMEOUT = 3.0  # 1284 id / LPT status
CANCEL_WAIT_SECONDS = 2.0  # after CancelIoEx: how long to wait for the driver to give up the I/O

FILE_FLAG_OVERLAPPED = 0x40000000
FILE_ATTRIBUTE_NORMAL = 0x80
ERROR_IO_PENDING = 997
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x102

# LPT status byte (standard parallel-port bits).
LPT_PAPER_EMPTY = 0x20
LPT_SELECTED = 0x10
LPT_NOT_ERROR = 0x08

_PATH_IDS = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)


class UsbPrintError(RuntimeError):
    pass


class UsbPrintTimeout(UsbPrintError):
    """The printer did not take the data within the time limit; the write was cancelled."""


def timeout_message(seconds: float) -> str:
    return f"Printer not responding for {seconds:g} s. Check paper and cover, then reprint."


def parse_lpt_status(value: int) -> dict[str, bool]:
    """One LPT status byte → flags. 0x20 paper empty, 0x10 selected, 0x08 not-error."""
    value = int(value) & 0xFF
    return {
        "paper_empty": bool(value & LPT_PAPER_EMPTY),
        "selected": bool(value & LPT_SELECTED),
        "error": not (value & LPT_NOT_ERROR),
    }


def lpt_warning(value: int | None) -> str:
    """A warning for Admin (never "offline": cheap printers report these bits wrong).
    ``None`` (IOCTL failed) and an all-zero byte (not implemented) say nothing."""
    if value is None or not (int(value) & 0xFF):
        return ""
    flags = parse_lpt_status(value)
    if flags["paper_empty"]:
        return "Paper out?"
    if flags["selected"] and flags["error"]:
        return "Printer reports an error (cover open?)"
    return ""


def path_ids(path: str) -> tuple[int, int] | None:
    match = _PATH_IDS.search(path or "")
    if not match:
        return None
    return int(match.group(1), 16), int(match.group(2), 16)


def parse_1284_id(raw: bytes) -> dict[str, str]:
    """``MFG:Xprinter;CMD:ESC/POS;MDL:XP-80C;`` (2-byte big-endian length first) → fields."""
    # The length prefix is not always right (some count the 2 bytes, some don't): use what came
    # back, up to the first NUL.
    body = raw[2:] if len(raw) >= 2 and raw[0] < 0x20 else raw
    text = body.split(b"\x00", 1)[0].decode("ascii", "replace")
    out: dict[str, str] = {}
    for part in text.split(";"):
        key, sep, value = part.partition(":")
        if sep:
            out[key.strip().upper()] = value.strip()
    aliases = {"MANUFACTURER": "MFG", "MODEL": "MDL", "COMMAND SET": "CMD"}
    for long, short in aliases.items():
        if long in out and short not in out:
            out[short] = out[long]
    return out


class _Win32:
    """The few SetupAPI / kernel32 calls, via ctypes (Windows only; a fake in tests)."""

    def __init__(self, kernel32: Any = None, setupapi: Any = None, get_last_error: Any = None):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.setupapi = setupapi if setupapi is not None else ctypes.WinDLL("setupapi", use_last_error=True)
        self.kernel32 = kernel32 if kernel32 is not None else ctypes.WinDLL("kernel32", use_last_error=True)
        self.get_last_error = get_last_error or ctypes.get_last_error
        # Buffers + OVERLAPPEDs of I/O the driver would not give up after CancelIoEx: the kernel
        # may still write into them, so they must never be freed (tiny, and should not happen).
        self.stuck: list = []

        class OVERLAPPED(ctypes.Structure):
            _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                        ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                        ("hEvent", wintypes.HANDLE)]

        self.OVERLAPPED = OVERLAPPED

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID),
                        ("Flags", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]

        self.GUID = GUID
        self.IFDATA = SP_DEVICE_INTERFACE_DATA
        if kernel32 is not None:  # a fake (tests): no ctypes signatures to set
            return
        k = self.kernel32
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                               ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                      ctypes.c_void_p]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CreateEventW.restype = wintypes.HANDLE
        k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k.GetOverlappedResult.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                                          wintypes.BOOL]
        s = self.setupapi
        if setupapi is not None:
            return
        s.SetupDiGetClassDevsW.restype = wintypes.HANDLE
        s.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
        s.SetupDiEnumDeviceInterfaces.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID),
                                                  wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
        s.SetupDiGetDeviceInterfaceDetailW.argtypes = [wintypes.HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                       ctypes.c_void_p, wintypes.DWORD,
                                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        s.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

    def _guid(self):
        import uuid

        u = uuid.UUID(GUID_USBPRINT)
        g = self.GUID()
        g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g

    def device_paths(self) -> list[str]:
        ctypes, wintypes, s = self.ctypes, self.wintypes, self.setupapi
        guid = self._guid()
        info = s.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x2 | 0x10)  # PRESENT | INTERFACE
        if not info or info == wintypes.HANDLE(-1).value:
            return []
        paths: list[str] = []
        try:
            index = 0
            while True:
                data = self.IFDATA()
                data.cbSize = ctypes.sizeof(self.IFDATA)
                if not s.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid), index, ctypes.byref(data)):
                    break
                index += 1
                need = wintypes.DWORD(0)
                s.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(data), None, 0, ctypes.byref(need), None)
                if not need.value:
                    continue
                buf = ctypes.create_string_buffer(need.value)
                # SP_DEVICE_INTERFACE_DETAIL_DATA_W.cbSize: 8 on 64-bit, 6 on 32-bit Windows.
                ctypes.c_uint32.from_buffer(buf).value = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                if s.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(data), buf, need, None, None):
                    paths.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
        finally:
            s.SetupDiDestroyDeviceInfoList(info)
        return paths

    def open(self, path: str):
        # 1.2.6: OVERLAPPED, so every write / IOCTL can be given up after a time limit.
        handle = self.kernel32.CreateFileW(path, 0x80000000 | 0x40000000, 0x1 | 0x2, None, 3,
                                           FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED, None)
        if not handle or handle == self.wintypes.HANDLE(-1).value:
            raise UsbPrintError(f"Can't open the USB printer (Windows error {self.get_last_error()})")
        return handle

    def _overlapped(self, handle, start, timeout: float, what: str, keep: tuple = ()) -> int:
        """Run one overlapped call (``start(ov_ptr)`` → BOOL) and wait at most ``timeout`` s.
        On timeout: CancelIoEx, wait (bounded) for the driver to finish cancelling, raise
        ``UsbPrintTimeout``. ``keep`` = buffers the kernel uses until the I/O is over."""
        ctypes, wintypes, k = self.ctypes, self.wintypes, self.kernel32
        event = k.CreateEventW(None, True, False, None)  # manual reset, not signalled
        if not event:
            raise UsbPrintError(f"USB {what} failed (CreateEvent, Windows error {self.get_last_error()})")
        ov = self.OVERLAPPED()
        ov.hEvent = event
        done = wintypes.DWORD(0)
        free_event = True
        try:
            if not start(ctypes.byref(ov)):
                err = self.get_last_error()
                if err != ERROR_IO_PENDING:
                    raise UsbPrintError(f"USB {what} failed (Windows error {err})")
                waited = k.WaitForSingleObject(event, max(1, int(timeout * 1000)))
                if waited != WAIT_OBJECT_0:
                    k.CancelIoEx(handle, ctypes.byref(ov))
                    # Wait for the cancel to land (never for ever: a driver that ignores the
                    # cancel must not freeze us again), then collect the result.
                    transferred = None  # unknown = maybe part sent (1.2.7: no backup route then)
                    if k.WaitForSingleObject(event, int(CANCEL_WAIT_SECONDS * 1000)) == WAIT_OBJECT_0:
                        if k.GetOverlappedResult(handle, ctypes.byref(ov), ctypes.byref(done), True):
                            return done.value  # it finished just before the cancel: not a failure
                        transferred = int(ov.InternalHigh or 0)  # bytes the printer took before the cancel
                    else:
                        free_event = False
                        self.stuck.append((ov, event, done, keep))
                    exc = UsbPrintTimeout(timeout_message(timeout))
                    exc.transferred = transferred
                    raise exc
            if not k.GetOverlappedResult(handle, ctypes.byref(ov), ctypes.byref(done), False):
                raise UsbPrintError(f"USB {what} failed (Windows error {self.get_last_error()})")
            return done.value
        finally:
            if free_event:
                k.CloseHandle(event)

    def write(self, handle, data: bytes, timeout: float = DEFAULT_WRITE_TIMEOUT) -> int:
        buf = self.ctypes.create_string_buffer(data, len(data))
        return self._overlapped(
            handle, lambda ov: self.kernel32.WriteFile(handle, buf, len(data), None, ov),
            timeout, "write", keep=(buf,),
        )

    def read(self, handle, size: int, timeout: float) -> bytes:
        """1.2.6: what the printer sends back (DLE EOT answers); b"" on a quiet printer is a
        timeout (``UsbPrintTimeout``), never a wait for ever."""
        buf = self.ctypes.create_string_buffer(size)
        got = self._overlapped(
            handle, lambda ov: self.kernel32.ReadFile(handle, buf, size, None, ov),
            timeout, "read", keep=(buf,),
        )
        return buf.raw[:got]

    def ioctl(self, handle, code: int, out_size: int, timeout: float = IOCTL_TIMEOUT) -> bytes:
        out = self.ctypes.create_string_buffer(out_size)
        got = self._overlapped(
            handle, lambda ov: self.kernel32.DeviceIoControl(handle, code, None, 0, out, out_size, None, ov),
            timeout, "status", keep=(out,),
        )
        return out.raw[:got]

    def device_id(self, handle) -> bytes:
        try:
            return self.ioctl(handle, IOCTL_USBPRINT_GET_1284_ID, 1024)
        except UsbPrintError:
            return b""

    def lpt_status(self, handle, timeout: float = IOCTL_TIMEOUT) -> int | None:
        """The printer's LPT status byte, None when the driver / printer won't say."""
        try:
            raw = self.ioctl(handle, IOCTL_USBPRINT_GET_LPT_STATUS, 1, timeout)
        except UsbPrintError:
            return None
        return raw[0] if raw else None

    def close(self, handle) -> None:
        self.kernel32.CloseHandle(handle)


def find_path(vendor_id: int, product_id: int, win: Any = None) -> str | None:
    win = win or _Win32()
    for path in win.device_paths():
        if path_ids(path) == (vendor_id, product_id):
            return path
    return None


class UsbPrintTransport:
    mode = "usb"

    def __init__(self, vendor_id: int, product_id: int, *, chunk: int = 4096, win: Any = None,
                 write_timeout: float = DEFAULT_WRITE_TIMEOUT):
        self.vendor_id = int(vendor_id)
        self.product_id = int(product_id)
        self.chunk = int(chunk)
        self.write_timeout = float(write_timeout) if write_timeout and write_timeout > 0 else DEFAULT_WRITE_TIMEOUT
        self._win = win
        # 1.2.6: what the last probe's LPT status said ("Paper out?"), "" = nothing to say.
        # A warning only: the agent keeps the printer online and sends it in meta.
        self.warning = ""

    @property
    def win(self):
        if self._win is None:
            self._win = _Win32()
        return self._win

    @property
    def ids(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"

    def _path(self) -> str:
        path = find_path(self.vendor_id, self.product_id, self.win)
        if not path:
            raise UsbPrintError(f"USB printer {self.ids} not found. Plug it in and switch it on.")
        return path

    def open(self) -> None:
        self._path()

    def lpt_status(self, path: str) -> int | None:
        """Ask the printer for its LPT status byte; any failure = None (ignored)."""
        try:
            handle = self.win.open(path)
        except Exception:
            return None
        try:
            return self.win.lpt_status(handle, min(IOCTL_TIMEOUT, self.write_timeout))
        except Exception:
            return None
        finally:
            try:
                self.win.close(handle)
            except Exception:
                pass

    def probe(self) -> tuple[bool, str]:
        try:
            path = self._path()
        except UsbPrintError as exc:
            self.warning = ""
            return False, str(exc)
        except Exception as exc:  # SetupAPI missing / failed
            self.warning = ""
            return False, f"USB check failed: {exc}"
        self.warning = lpt_warning(self.lpt_status(path))
        return True, f"USB {self.ids}"

    def query_status(self, command: bytes, timeout: float = 1.0) -> bytes | None:
        """1.2.6: send a DLE EOT request and read the printer's answer, within ``timeout`` for
        the write and for the read. None = no answer (one-way printer, busy, unplugged…).
        Never raises."""
        try:
            handle = self.win.open(self._path())
        except Exception:
            return None
        try:
            try:  # drop a late answer to an earlier request (it would be read as this one's)
                self.win.read(handle, 16, 0.05)
            except Exception:
                pass
            self.win.write(handle, command, timeout)
            data = self.win.read(handle, 16, timeout)
            return bytes(data) if data else None
        except Exception:
            return None
        finally:
            try:
                self.win.close(handle)
            except Exception:
                pass

    def write(self, data: bytes) -> int:
        """Send the job chunk by chunk, each within ``write_timeout``. A timeout cancels the
        write and raises: the rest is never sent and nothing is retried (the cashier reprints)."""
        try:
            handle = self.win.open(self._path())
        except Exception as exc:
            exc.nothing_sent = True  # 1.2.7: the backup route may print it
            raise
        total = 0
        try:
            for i in range(0, len(data), self.chunk):
                try:
                    total += self.win.write(handle, data[i: i + self.chunk], self.write_timeout)
                except Exception as exc:
                    # Nothing sent only when this was the first chunk and the printer took 0 bytes
                    # of it (an error at once, or a timeout whose cancel says 0). Unknown = part sent.
                    took = getattr(exc, "transferred", None) if isinstance(exc, UsbPrintTimeout) else 0
                    if total == 0 and took == 0:
                        exc.nothing_sent = True
                    raise
            return total
        finally:
            try:
                self.win.close(handle)
            except Exception:
                pass

    def close(self) -> None:
        return


def list_devices(win: Any = None) -> list[dict[str, Any]]:
    """USB printer-class devices as Add-printer choices (``kind: usb``), named from their 1284 id."""
    try:
        win = win or _Win32()
        paths = win.device_paths()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for path in paths:
        ids = path_ids(path)
        if not ids:
            continue
        vid, pid = ids
        key = f"usb:{vid:04x}:{pid:04x}"
        if any(d["key"] == key for d in out):
            continue
        name, cmd = "", ""
        try:
            handle = win.open(path)
            try:
                fields = parse_1284_id(win.device_id(handle))
            finally:
                win.close(handle)
            name = " ".join(x for x in (fields.get("MFG"), fields.get("MDL")) if x)
            cmd = fields.get("CMD", "")
        except Exception:
            pass  # busy (printing): the ids are enough
        out.append({
            "kind": "usb",
            "key": key,
            "label": name or "USB printer",
            "detail": f"USB · {vid:04x}:{pid:04x}" + (f" · {cmd}" if cmd else ""),
            "likely": True,
            "choice": {"transport": "usb", "usb": {"vendor_id": vid, "product_id": pid}},
        })
    out.sort(key=lambda d: d["label"].lower())
    return out

