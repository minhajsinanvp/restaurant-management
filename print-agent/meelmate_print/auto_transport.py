"""Pick USB if plugged, else Bluetooth serial — both configs stay in yaml."""
from __future__ import annotations

from pathlib import Path

from meelmate_print.bluetooth_transport import BluetoothTransport, BluetoothTransportError
from meelmate_print.config import AgentConfig
from meelmate_print.usb_transport import UsbTransport, UsbTransportError


class AutoTransportError(RuntimeError):
    pass


class AutoTransport:
    """
    Prefer USB when the Food Chow is plugged in.
    Else use Bluetooth SPP (/dev/cu.*) if the port exists / opens.
    Re-resolves on write failure so unplug/replug mid-run works.
    """

    def __init__(self, cfg: AgentConfig):
        self.cfg = cfg
        self._active = None
        self._mode = ""

    @property
    def mode(self) -> str:
        return self._mode or "none"

    def open(self) -> None:
        self._resolve(force=True)

    def write(self, data: bytes) -> int:
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                if self._active is None:
                    self._resolve(force=True)
                assert self._active is not None
                return self._active.write(data)
            except Exception as exc:
                last_err = exc
                print(f"  transport {self._mode or '?'} failed: {exc}")
                self._close_quiet()
                if attempt == 0:
                    self._resolve(force=True)
        raise AutoTransportError(
            f"No printer available (USB + Bluetooth failed): {last_err}"
        )

    def close(self) -> None:
        self._close_quiet()

    def _close_quiet(self) -> None:
        if self._active is not None:
            try:
                self._active.close()
            except Exception:
                pass
        self._active = None
        self._mode = ""

    def _resolve(self, *, force: bool = False) -> None:
        if self._active is not None and not force:
            return
        self._close_quiet()
        errors: list[str] = []

        # 1) USB first
        try:
            usb = UsbTransport(self.cfg.usb)
            usb.open()
            self._active = usb
            self._mode = "usb"
            print("  using USB")
            return
        except UsbTransportError as exc:
            errors.append(f"usb: {exc}")

        # 2) Bluetooth if port looks present (or try open anyway)
        port = self.cfg.bluetooth.port
        if not Path(port).exists():
            errors.append(f"bluetooth: port missing ({port})")
        else:
            try:
                bc = self.cfg.bluetooth
                bt = BluetoothTransport(
                    port,
                    bc.baudrate,
                    address=bc.address,
                    settle_seconds=bc.settle_seconds,
                )
                bt.open()
                self._active = bt
                self._mode = "bluetooth"
                print(f"  using Bluetooth ({port})")
                return
            except BluetoothTransportError as exc:
                errors.append(f"bluetooth: {exc}")

        raise AutoTransportError("; ".join(errors))
