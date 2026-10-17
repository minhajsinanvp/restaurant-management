"""Bluetooth SPP transport — jubail-style raw device write.

Jubail (Linux) success path:
  rfcomm bind → open('/dev/rfcomm0', 'wb') → write ESC/POS → flush
  No pyserial, no baudrate.

On macOS the paired SPP node is usually /dev/cu.BlueToothPrinter.
pyserial can accept writes while the link is half-dead (ghost write).
This transport mirrors jubail: binary open + one write + flush, with
optional blueutil disconnect/reconnect so the cu node is actually linked.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path


class BluetoothTransportError(RuntimeError):
    pass


def bluetooth_from_config(bc):
    """``bluetooth:`` yaml block -> transport. ``method`` (0.5.1): ``file`` writes the cu
    node (this module); ``rfcomm`` opens an IOBluetooth channel (rfcomm_transport)."""
    method = (bc.method or "file").strip().lower()
    if method == "rfcomm":
        from meelmate_print.rfcomm_transport import RfcommTransport

        return RfcommTransport(bc.address, channel=bc.channel, drain_seconds=bc.drain_seconds)
    if method != "file":
        raise BluetoothTransportError(
            f"Unknown bluetooth.method {bc.method!r} (use file | rfcomm)"
        )
    return BluetoothTransport(
        bc.port,
        bc.baudrate,
        address=bc.address,
        settle_seconds=bc.settle_seconds,
        drain_seconds=bc.drain_seconds,
        force_reconnect=bc.force_reconnect,
    )


class BluetoothTransport:
    def __init__(
        self,
        port: str,
        baudrate: int = 9600,  # kept for config compat; unused (jubail has no baud)
        address: str = "",
        settle_seconds: float = 2.0,
        drain_seconds: float = 1.0,
        force_reconnect: bool = True,
    ):
        self.port = port
        self.baudrate = baudrate
        self.address = (address or "").strip()
        self.settle_seconds = settle_seconds
        self.drain_seconds = drain_seconds
        self.force_reconnect = force_reconnect

    def open(self) -> None:
        print(
            f"  bluetooth open port={self.port} (raw file, jubail-style)"
            + (f" address={self.address}" if self.address else "")
        )
        self._ensure_link(force=True)
        self._wait_for_port()
        # Prove open works, then close — write() opens again like jubail per job
        with open(self.port, "wb") as _:
            pass
        time.sleep(0.3)

    def write(self, data: bytes) -> int:
        self._ensure_link(force=self.force_reconnect)
        self._wait_for_port()
        time.sleep(self.settle_seconds)

        # Same ESC framing as jubail _print_to_device_file
        if not data.startswith(b"\x1b\x40"):
            payload = b"\x1b\x40" + data
        else:
            payload = data

        try:
            with open(self.port, "wb") as dev:
                n = dev.write(payload)
                dev.flush()
                # Brief hold before close so RFCOMM drains (jubail relies on with-block)
                time.sleep(self.drain_seconds)
        except OSError as exc:
            raise BluetoothTransportError(
                f"Raw write to {self.port} failed: {exc}. "
                "Re-pair PIN 1234, unplug USB, set bluetooth.address."
            ) from exc

        linked = self._is_linked()
        print(
            f"  bluetooth raw-wrote {n} bytes via {self.port} linked={linked}"
        )
        if self.address and not linked:
            raise BluetoothTransportError(
                f"Wrote {n} bytes but bluetooth not linked ({self.address}) — "
                "likely ghost write. Check blueutil --connect."
            )
        return n

    def close(self) -> None:
        return

    def probe(self) -> tuple[bool, str]:
        """Printer check (0.6.0). With an address: link up, or blueutil can bring it up.
        Without one only the paired cu node can be checked."""
        if not Path(self.port).exists():
            return False, f"Port missing ({self.port}). Pair the printer in Bluetooth settings."
        if not self.address:
            return True, self.port
        try:
            self._ensure_link(force=False)
        except BluetoothTransportError as exc:
            return False, str(exc)
        return True, self.port

    def _wait_for_port(self, timeout: float = 10.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if Path(self.port).exists():
                return
            time.sleep(0.25)
        raise BluetoothTransportError(
            f"Port missing ({self.port}). Pair printer; "
            "blueutil --connect <address> if needed."
        )

    def _is_linked(self) -> bool:
        if not self.address:
            return Path(self.port).exists()
        blueutil = shutil.which("blueutil")
        if not blueutil:
            return Path(self.port).exists()
        try:
            proc = subprocess.run(
                [blueutil, "--is-connected", self.address],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            return proc.stdout.strip() == "1"
        except Exception:
            return False

    def _ensure_link(self, *, force: bool = False) -> None:
        if not self.address:
            print("  bluetooth: no address (skip blueutil; raw open only)")
            return
        blueutil = shutil.which("blueutil")
        if not blueutil:
            print("  bluetooth: blueutil not found (raw open only)")
            return
        try:
            if force or not self._is_linked():
                print(f"  bluetooth: blueutil --disconnect {self.address}")
                subprocess.run(
                    [blueutil, "--disconnect", self.address],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                time.sleep(1.5)
                print(f"  bluetooth: blueutil --connect {self.address}")
                proc = subprocess.run(
                    [blueutil, "--connect", self.address],
                    capture_output=True,
                    text=True,
                    timeout=35,
                    check=False,
                )
                time.sleep(2.5)
                if not self._is_linked():
                    raise BluetoothTransportError(
                        f"Bluetooth not connected ({self.address}). "
                        f"connect exit={proc.returncode} {proc.stderr.strip()}. "
                        "Wake printer, unplug USB, re-pair PIN 1234."
                    )
                print(f"  bluetooth: linked ({self.address})")
            else:
                print(f"  bluetooth: already linked ({self.address})")
        except BluetoothTransportError:
            raise
        except Exception as exc:
            raise BluetoothTransportError(
                f"blueutil link check failed: {exc}"
            ) from exc
