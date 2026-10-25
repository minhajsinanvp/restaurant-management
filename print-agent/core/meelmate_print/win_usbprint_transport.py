"""Direct USB on Windows (1.1.0): write to a USB receipt printer through Windows' own printer-class
driver (usbprint.sys), with nothing to install (no Zadig / WinUSB, the Windows printer queue
keeps working). Config is the same ``usb: {vendor_id, product_id}`` as on the Mac.

Devices are the ``GUID_DEVINTERFACE_USBPRINT`` interfaces (SetupAPI); the device path holds
``vid_XXXX&pid_YYYY``. A write is ``CreateFile`` + ``WriteFile`` + ``CloseHandle``. The printer's
IEEE 1284 id (``IOCTL_USBPRINT_GET_1284_ID``) gives its make and model for the Add-printer list.
See print-agent.md § Windows app.
"""
from __future__ import annotations

import re
from typing import Any

GUID_USBPRINT = "{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"
IOCTL_USBPRINT_GET_1284_ID = 0x220034
_PATH_IDS = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)


class UsbPrintError(RuntimeError):
    pass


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

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID),
                        ("Flags", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]

        self.GUID = GUID
        self.IFDATA = SP_DEVICE_INTERFACE_DATA
        k = self.kernel32
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                      ctypes.c_void_p]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        s = self.setupapi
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
        handle = self.kernel32.CreateFileW(path, 0x80000000 | 0x40000000, 0x1 | 0x2, None, 3, 0x80, None)
        if not handle or handle == self.wintypes.HANDLE(-1).value:
            raise UsbPrintError(f"Can't open the USB printer (Windows error {self.ctypes.get_last_error()})")
        return handle

    def write(self, handle, data: bytes) -> int:
        written = self.wintypes.DWORD(0)
        buf = self.ctypes.create_string_buffer(data, len(data))
        if not self.kernel32.WriteFile(handle, buf, len(data), self.ctypes.byref(written), None):
            raise UsbPrintError(f"USB write failed (Windows error {self.ctypes.get_last_error()})")
        return written.value

    def device_id(self, handle) -> bytes:
        out = self.ctypes.create_string_buffer(1024)
        got = self.wintypes.DWORD(0)
        if not self.kernel32.DeviceIoControl(handle, IOCTL_USBPRINT_GET_1284_ID, None, 0, out, 1024,
                                             self.ctypes.byref(got), None):
            return b""
        return out.raw[: got.value]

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

    def __init__(self, vendor_id: int, product_id: int, *, chunk: int = 4096, win: Any = None):
        self.vendor_id = int(vendor_id)
        self.product_id = int(product_id)
        self.chunk = int(chunk)
        self._win = win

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

    def probe(self) -> tuple[bool, str]:
        try:
            self._path()
        except UsbPrintError as exc:
            return False, str(exc)
        except Exception as exc:  # SetupAPI missing / failed
            return False, f"USB check failed: {exc}"
        return True, f"USB {self.ids}"

    def write(self, data: bytes) -> int:
        handle = self.win.open(self._path())
        try:
            total = 0
            for i in range(0, len(data), self.chunk):
                total += self.win.write(handle, data[i: i + self.chunk])
            return total
        finally:
            self.win.close(handle)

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

