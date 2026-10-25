"""Bluetooth RFCOMM transport — macOS IOBluetooth, no /dev/cu.* node (agent 0.5.1).

On recent macOS the paired SPP node (/dev/cu.BlueToothPrinter) can take every byte
while nothing reaches the printer, even with ``blueutil --is-connected`` = 1, so the
job is acked ``printed`` over a blank roll. This transport opens the printer's SPP
(RFCOMM) channel through IOBluetooth and checks the status of every step, so a dead
link fails the job instead.

Needs pyobjc-framework-IOBluetooth (Python >= 3.10) and Bluetooth permission for the
process (Privacy & Security -> Bluetooth); without permission macOS aborts the process.
"""
from __future__ import annotations

import time
from typing import Any

from meelmate_print.bluetooth_transport import BluetoothTransportError

ESC_INIT = b"\x1b\x40"
DEFAULT_MTU = 127  # RFCOMM default frame size when the channel reports none


class RfcommTransportError(BluetoothTransportError):
    pass


def _status(code: Any) -> str:
    return f"0x{int(code) & 0xFFFFFFFF:08x}"


def normalize_address(address: str) -> str:
    """'66:32:D8:85:FB:52' -> '66-32-d8-85-fb-52' (the form IOBluetooth takes)."""
    digits = "".join(ch for ch in (address or "").lower() if ch not in ":- ")
    if len(digits) != 12 or any(ch not in "0123456789abcdef" for ch in digits):
        raise RfcommTransportError(
            f"bluetooth.address {address!r} is not a Bluetooth address "
            "(want e.g. 66:32:D8:85:FB:52 from blueutil --paired)"
        )
    return "-".join(digits[i:i + 2] for i in range(0, 12, 2))


_DELEGATE_CLS = None


def _delegate_class(ns_object):
    # An Objective-C class can only be registered once per process.
    global _DELEGATE_CLS
    if _DELEGATE_CLS is None:

        class MeelMateRfcommDelegate(ns_object):
            def rfcommChannelClosed_(self, channel):
                print("  rfcomm: channel closed")

        _DELEGATE_CLS = MeelMateRfcommDelegate
    return _DELEGATE_CLS


class IOBluetoothBackend:
    """The only IOBluetooth touch points, so tests can swap in a fake."""

    def __init__(self):
        try:
            import IOBluetooth
            from Foundation import NSDate, NSObject, NSRunLoop
        except ImportError as exc:
            raise RfcommTransportError(
                "bluetooth.method rfcomm needs pyobjc-framework-IOBluetooth "
                "(Python >= 3.10): pip install -r requirements.txt"
            ) from exc
        self._devices = IOBluetooth.IOBluetoothDevice
        self._date = NSDate
        self._run_loop = NSRunLoop
        self._delegate = _delegate_class(NSObject).alloc().init()

    def device(self, address: str):
        return self._devices.deviceWithAddressString_(address)

    def delegate(self):
        return self._delegate

    def pump(self, seconds: float) -> None:
        """Let IOBluetooth deliver callbacks on this thread's run loop."""
        self._run_loop.currentRunLoop().runUntilDate_(
            self._date.dateWithTimeIntervalSinceNow_(seconds)
        )


IMAGING_MAJOR_CLASS = 0x06  # Bluetooth "Imaging" major device class (printers, scanners)


def paired_devices(backend: Any = None) -> list[dict[str, Any]]:
    """Paired Bluetooth devices for the Mac app's printer menu (``--list-bluetooth``).
    Printers (Imaging class) first; cheap printers often report no class, so the rest
    are listed too."""
    if backend is None:
        try:
            import IOBluetooth
        except ImportError as exc:
            raise RfcommTransportError(
                "Listing Bluetooth printers needs pyobjc-framework-IOBluetooth"
            ) from exc
        devices = IOBluetooth.IOBluetoothDevice.pairedDevices() or []
    else:
        devices = backend.paired()
    out: list[dict[str, Any]] = []
    for dev in devices:
        raw = str(dev.addressString() or "")
        try:
            address = normalize_address(raw).replace("-", ":").upper()
        except RfcommTransportError:
            continue
        out.append(
            {
                "address": address,
                "name": str(dev.name() or address),
                "connected": bool(dev.isConnected()),
                "is_printer": int(dev.deviceClassMajor() or 0) == IMAGING_MAJOR_CLASS,
            }
        )
    out.sort(key=lambda d: (not d["is_printer"], d["name"].lower()))
    return out


class RfcommTransport:
    def __init__(
        self,
        address: str,
        channel: int = 0,
        drain_seconds: float = 1.0,
        connect_seconds: float = 8.0,
        sdp_seconds: float = 6.0,
        probe_seconds: float = 5.0,
        backend: Any = None,
    ):
        if not (address or "").strip():
            raise RfcommTransportError(
                "bluetooth.method rfcomm needs bluetooth.address (blueutil --paired)"
            )
        self.address = normalize_address(address)
        self.channel = int(channel or 0)
        self.drain_seconds = drain_seconds
        self.connect_seconds = connect_seconds
        self.sdp_seconds = sdp_seconds
        self.probe_seconds = probe_seconds
        self._backend = backend

    @property
    def backend(self):
        if self._backend is None:
            self._backend = IOBluetoothBackend()
        return self._backend

    def open(self) -> None:
        # Only prove the printer is known + paired; the link is made per job, so a
        # printer that is asleep when the agent starts does not stop the agent.
        dev = self._device()
        print(
            f"  bluetooth open rfcomm address={self.address} name={dev.name()!r}"
            + (f" channel={self.channel}" if self.channel else "")
        )

    def write(self, data: bytes) -> int:
        payload = data if data.startswith(ESC_INIT) else ESC_INIT + data
        dev = self._device()
        self._connect(dev)
        chan_id = self._channel_id(dev)
        status, chan = dev.openRFCOMMChannelSync_withChannelID_delegate_(
            None, chan_id, self.backend.delegate()
        )
        if status != 0 or chan is None:
            raise RfcommTransportError(
                f"RFCOMM channel {chan_id} open failed ({_status(status)}). "
                "Wake the printer; disconnect it from any phone."
            )
        try:
            mtu = int(chan.getMTU() or 0) or DEFAULT_MTU
            for start in range(0, len(payload), mtu):
                chunk = payload[start:start + mtu]
                status = chan.writeSync_length_(chunk, len(chunk))
                if status != 0:
                    raise RfcommTransportError(
                        f"RFCOMM write failed at byte {start}/{len(payload)} ({_status(status)})"
                    )
                self.backend.pump(0.05)
            # Hold the channel open while the printer drains its buffer.
            self.backend.pump(self.drain_seconds)
        finally:
            chan.closeChannel()
            self.backend.pump(0.2)
        print(f"  rfcomm: wrote {len(payload)} bytes on channel {chan_id} (mtu {mtu})")
        return len(payload)

    def close(self) -> None:
        return

    def probe(self) -> tuple[bool, str]:
        """Printer check (0.6.0): reachable now? A link we open only to check is closed
        again, so the printer is free for phones and sleeps as before."""
        try:
            dev = self._device()
        except RfcommTransportError as exc:
            return False, str(exc)
        name = str(dev.name() or self.address)
        if dev.isConnected():
            return True, name
        status = dev.openConnection()
        deadline = time.monotonic() + self.probe_seconds
        while not dev.isConnected() and time.monotonic() < deadline:
            self.backend.pump(0.25)
        if not dev.isConnected():
            return False, (
                f"{name} not reachable ({_status(status)}). "
                "Printer on and in range? Disconnect it from any phone."
            )
        dev.closeConnection()
        self.backend.pump(0.2)
        return True, name

    def _device(self):
        dev = self.backend.device(self.address)
        if dev is None:
            raise RfcommTransportError(f"No Bluetooth device {self.address}")
        if not dev.isPaired():
            raise RfcommTransportError(
                f"Printer {self.address} is not paired with this Mac. "
                "Pair in System Settings -> Bluetooth (PIN 1234)."
            )
        return dev

    def _connect(self, dev) -> None:
        if dev.isConnected():
            return
        status = dev.openConnection()
        deadline = time.monotonic() + self.connect_seconds
        while not dev.isConnected() and time.monotonic() < deadline:
            self.backend.pump(0.25)
        if not dev.isConnected():
            raise RfcommTransportError(
                f"Bluetooth connect to {self.address} failed ({_status(status)}). "
                "Printer on and in range? Disconnect it from any phone."
            )
        print(f"  rfcomm: connected {self.address}")

    def _channel_id(self, dev) -> int:
        # Looked up every job: this printer moved its SPP channel (2 -> 1) between
        # connections, so a channel remembered from agent start can go stale.
        if self.channel:
            return self.channel
        records = list(dev.services() or [])
        if not records:
            dev.performSDPQuery_(None)
            deadline = time.monotonic() + self.sdp_seconds
            while not records and time.monotonic() < deadline:
                self.backend.pump(0.25)
                records = list(dev.services() or [])
        for record in records:
            status, chan_id = record.getRFCOMMChannelID_(None)
            if status == 0 and chan_id:
                print(f"  rfcomm: printer serial channel {chan_id}")
                return int(chan_id)
        raise RfcommTransportError(
            f"Printer {self.address} offers no serial (RFCOMM/SPP) service. "
            "Set bluetooth.channel, or use USB / WiFi."
        )
