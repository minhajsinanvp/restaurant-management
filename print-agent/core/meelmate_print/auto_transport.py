"""Pick USB → Bluetooth → network (WiFi :9100). Config stays in yaml."""
from __future__ import annotations

from meelmate_print.bluetooth_transport import BluetoothTransportError, bluetooth_from_config
from meelmate_print.config import AgentConfig
from meelmate_print.network_transport import NetworkTransport, NetworkTransportError
from meelmate_print.usb_transport import UsbTransport, UsbTransportError


class AutoTransportError(RuntimeError):
    pass


class AutoTransport:
    """
    Prefer USB when the Food Chow is plugged in.
    Else Bluetooth SPP (jubail-style raw /dev/cu.*).
    Else WiFi ESC/POS host:9100 if network.host is set.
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
            f"No printer available (USB + Bluetooth + network failed): {last_err}"
        )

    def close(self) -> None:
        self._close_quiet()

    def probe(self) -> tuple[bool, str]:
        """The printer in use answers, else whichever of usb → bluetooth → network opens."""
        if self._active is not None:
            ok, detail = self._active.probe()
            if ok:
                return ok, detail
        try:
            self._resolve(force=True)
        except AutoTransportError as exc:
            return False, str(exc)
        assert self._active is not None
        return self._active.probe()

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

        try:
            usb = UsbTransport(self.cfg.usb)
            usb.open()
            self._active = usb
            self._mode = "usb"
            print("  using USB")
            return
        except UsbTransportError as exc:
            errors.append(f"usb: {exc}")

        bc = self.cfg.bluetooth
        where = f"rfcomm {bc.address}" if bc.method == "rfcomm" else bc.port
        try:
            bt = bluetooth_from_config(bc)
            bt.open()
            self._active = bt
            self._mode = "bluetooth"
            print(f"  using Bluetooth ({where})")
            return
        except BluetoothTransportError as exc:
            errors.append(f"bluetooth: {exc}")
        except OSError as exc:
            errors.append(f"bluetooth: {exc}")

        if self.cfg.network.host:
            try:
                net = NetworkTransport(
                    self.cfg.network.host,
                    self.cfg.network.port,
                    self.cfg.network.timeout,
                )
                net.open()
                self._active = net
                self._mode = "network"
                print(f"  using network {self.cfg.network.host}:{self.cfg.network.port}")
                return
            except NetworkTransportError as exc:
                errors.append(f"network: {exc}")
        else:
            errors.append("network: host not set")

        raise AutoTransportError("; ".join(errors))
