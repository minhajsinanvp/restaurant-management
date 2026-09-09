"""Bluetooth SPP / RFCOMM serial transport (macOS cu.* after pair).

macOS often accepts writes on a long-held /dev/cu.* while the printer
prints nothing. Re-open the port (and optionally blueutil --connect)
on every write — that matched lab success with Food Chow / HOIN.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path


class BluetoothTransportError(RuntimeError):
    pass


class BluetoothTransport:
    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        address: str = "",
        settle_seconds: float = 1.5,
    ):
        self.port = port
        self.baudrate = baudrate
        self.address = (address or "").strip()
        self.settle_seconds = settle_seconds
        self._ser = None

    def open(self) -> None:
        """Ensure link + prove the serial node opens (then close; write reopens)."""
        self._ensure_link()
        self._open_serial()
        self.close()

    def write(self, data: bytes) -> int:
        self.close()
        self._ensure_link()
        self._open_serial()
        try:
            if not self._ser or not self._ser.is_open:
                raise BluetoothTransportError("Bluetooth serial not open")
            total = 0
            chunk = 64
            for i in range(0, len(data), chunk):
                total += self._ser.write(data[i : i + chunk])
                self._ser.flush()
                time.sleep(0.02)
            time.sleep(0.3)
            return total
        finally:
            self.close()

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def _open_serial(self) -> None:
        try:
            import serial
        except ImportError as exc:
            raise BluetoothTransportError(
                "pyserial not installed — pip install pyserial"
            ) from exc
        if not Path(self.port).exists():
            raise BluetoothTransportError(
                f"Port missing ({self.port}). Pair printer; "
                "blueutil --connect <address> if needed."
            )
        try:
            self._ser = serial.Serial(
                self.port,
                baudrate=self.baudrate,
                timeout=2,
                write_timeout=15,
            )
        except Exception as exc:
            raise BluetoothTransportError(
                f"Cannot open {self.port}: {exc}. "
                "Pair printer in macOS Bluetooth (PIN 1234), unplug USB."
            ) from exc
        time.sleep(self.settle_seconds)

    def _ensure_link(self) -> None:
        if not self.address:
            return
        blueutil = shutil.which("blueutil")
        if not blueutil:
            return
        try:
            connected = subprocess.run(
                [blueutil, "--is-connected", self.address],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if connected.stdout.strip() == "1":
                return
            proc = subprocess.run(
                [blueutil, "--connect", self.address],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            time.sleep(1.0)
            again = subprocess.run(
                [blueutil, "--is-connected", self.address],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if again.stdout.strip() != "1":
                raise BluetoothTransportError(
                    f"Bluetooth not connected ({self.address}). "
                    f"connect exit={proc.returncode} {proc.stderr.strip()}"
                )
        except BluetoothTransportError:
            raise
        except Exception as exc:
            raise BluetoothTransportError(
                f"blueutil link check failed: {exc}"
            ) from exc
