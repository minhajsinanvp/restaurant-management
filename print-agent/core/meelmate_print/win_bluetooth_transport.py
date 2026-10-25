"""Bluetooth on Windows (1.1.0): a classic (SPP) Bluetooth receipt printer paired in Windows
Settings → Bluetooth. Windows gives it an **outgoing COM port** ("Standard Serial over
Bluetooth link"); the config stores the printer's **address** and the port is looked up at every
open, because Windows renumbers COM ports after re-pairing. ``method: socket`` writes over a
Python RFCOMM socket instead (no COM port). See print-agent.md § Windows app.
"""
from __future__ import annotations

import re
import socket
import time
from typing import Any, Callable

# BTHENUM\{00001101-…}_LOCALMFG&0002\7&2F0A8E1C&0&6632D885FB52_C00000000 → 6632D885FB52
_HWID_ADDR = re.compile(r"&([0-9A-F]{12})_", re.I)


class WinBluetoothError(RuntimeError):
    pass


def norm_address(value: str) -> str:
    hexes = re.sub(r"[^0-9A-Fa-f]", "", value or "").upper()
    if len(hexes) != 12:
        raise WinBluetoothError(f"Not a Bluetooth address: {value!r}")
    return ":".join(hexes[i: i + 2] for i in range(0, 12, 2))


def _default_ports():
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise WinBluetoothError("Bluetooth printers need pyserial") from exc
    return list_ports.comports()


def bluetooth_ports(ports: list | None = None) -> list[dict[str, str]]:
    """Outgoing Bluetooth serial ports: ``[{port, address}]``. Incoming ports (address
    000000000000) are skipped: printing goes out."""
    out = []
    for p in ports if ports is not None else _default_ports():
        hwid = str(getattr(p, "hwid", "") or "")
        if "BTHENUM" not in hwid.upper():
            continue
        match = _HWID_ADDR.search(hwid)
        if not match or match.group(1) == "000000000000":
            continue
        out.append({"port": str(p.device), "address": norm_address(match.group(1))})
    return out


def port_for(address: str, ports: list | None = None) -> str | None:
    want = norm_address(address)
    for row in bluetooth_ports(ports):
        if row["address"] == want:
            return row["port"]
    return None


def device_name(address: str, reg: Any = None) -> str:
    """The paired device's name from the registry (BTHPORT\\Parameters\\Devices\\<addr>\\Name)."""
    try:
        if reg is None:
            import winreg as reg  # noqa: N813
        key = rf"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\{norm_address(address).replace(':', '').lower()}"
        with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, key) as handle:
            value, _type = reg.QueryValueEx(handle, "Name")
    except Exception:
        return ""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).split(b"\x00", 1)[0].decode("utf-8", "replace")
    return str(value or "").strip()


class WinBluetoothTransport:
    mode = "bluetooth"

    def __init__(
        self,
        address: str,
        *,
        method: str = "com",
        channel: int = 1,
        chunk: int = 512,
        chunk_delay: float = 0.02,
        ports: Callable[[], list] | None = None,
        open_serial: Callable[..., Any] | None = None,
        open_socket: Callable[[], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.address = norm_address(address)
        self.method = (method or "com").lower()
        if self.method in ("rfcomm", "file"):  # a Mac config: on Windows that's the COM port
            self.method = "com"
        self.channel = int(channel or 1)
        self.chunk = max(64, int(chunk))
        self.chunk_delay = float(chunk_delay)
        self._ports = ports or _default_ports
        self._open_serial = open_serial
        self._open_socket = open_socket
        self.sleep = sleep

    def _port(self) -> str:
        port = port_for(self.address, self._ports())
        if not port:
            raise WinBluetoothError(
                f"Bluetooth printer {self.address} has no COM port. Pair it in Windows Settings → "
                "Bluetooth (PIN 0000 or 1234), then try again."
            )
        return port

    def open(self) -> None:
        if self.method == "com":
            self._port()

    def probe(self) -> tuple[bool, str]:
        """Paired with an outgoing COM port. The port is not opened: that would wake the
        printer and drain its battery every 30 s."""
        if self.method == "socket":
            return True, f"Bluetooth {self.address}"
        try:
            return True, f"Bluetooth {self.address} ({self._port()})"
        except WinBluetoothError as exc:
            return False, str(exc)

    def _chunks(self, data: bytes):
        for i in range(0, len(data), self.chunk):
            yield data[i: i + self.chunk]

    def write(self, data: bytes) -> int:
        if self.method == "socket":
            return self._write_socket(data)
        port = self._port()
        opener = self._open_serial
        if opener is None:
            import serial

            opener = serial.Serial
        try:
            dev = opener(port, baudrate=9600, timeout=2, write_timeout=15)
        except Exception as exc:
            raise WinBluetoothError(
                f"Bluetooth printer {self.address} ({port}) did not connect: {exc}. Is it on and near?"
            ) from exc
        total = 0
        try:
            for part in self._chunks(data):
                total += dev.write(part) or 0
                self.sleep(self.chunk_delay)
            dev.flush()
            self.sleep(0.5)  # let the link drain before closing
        except Exception as exc:
            raise WinBluetoothError(f"Bluetooth write to {port} failed: {exc}") from exc
        finally:
            try:
                dev.close()
            except Exception:
                pass
        return total

    def _write_socket(self, data: bytes) -> int:
        try:
            sock = (
                self._open_socket()
                if self._open_socket
                else socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            )
        except (AttributeError, OSError) as exc:
            raise WinBluetoothError(f"Bluetooth sockets are not available: {exc}") from exc
        try:
            sock.settimeout(15)
            sock.connect((self.address, self.channel))
            for part in self._chunks(data):
                sock.sendall(part)
                self.sleep(self.chunk_delay)
            self.sleep(0.5)
        except OSError as exc:
            raise WinBluetoothError(f"Bluetooth printer {self.address} did not connect: {exc}") from exc
        finally:
            sock.close()
        return len(data)

    def close(self) -> None:
        return


def list_devices(ports: list | None = None, reg: Any = None) -> list[dict[str, Any]]:
    """Paired Bluetooth printers with a COM port, as Add-printer choices (``kind: bluetooth``)."""
    try:
        rows = bluetooth_ports(ports)
    except WinBluetoothError:
        return []
    out = []
    for row in rows:
        name = device_name(row["address"], reg) or "Bluetooth device"
        out.append({
            "kind": "bluetooth",
            "key": f"bt:{row['address']}",
            "label": name,
            "detail": f"Bluetooth · {row['address']} · {row['port']}",
            "likely": "print" in name.lower() or name == "Bluetooth device",
            "choice": {"transport": "bluetooth", "bluetooth": {"method": "com", "address": row["address"]}},
        })
    out.sort(key=lambda d: (not d["likely"], d["label"].lower()))
    return out
