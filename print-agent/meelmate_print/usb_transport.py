"""USB ESC/POS transport (Food Chow / generic USB printer class)."""
from __future__ import annotations

from meelmate_print.config import UsbConfig


class UsbTransportError(RuntimeError):
    pass


class UsbTransport:
    def __init__(self, cfg: UsbConfig):
        self.cfg = cfg
        self._dev = None
        self._ep_out = None
        self._intf_num = 0

    def open(self) -> None:
        try:
            import usb.core
            import usb.util
            import usb.backend.libusb1
        except ImportError as exc:
            raise UsbTransportError("pyusb not installed") from exc

        backend = None
        if self.cfg.libusb_path:
            backend = usb.backend.libusb1.get_backend(
                find_library=lambda _: self.cfg.libusb_path
            )
        else:
            backend = usb.backend.libusb1.get_backend()

        dev = usb.core.find(
            idVendor=self.cfg.vendor_id,
            idProduct=self.cfg.product_id,
            backend=backend,
        )
        if dev is None:
            raise UsbTransportError(
                f"USB printer not found "
                f"({self.cfg.vendor_id:#06x}:{self.cfg.product_id:#06x}). "
                "Plug in, power on, close lid."
            )

        try:
            if dev.is_kernel_driver_active(0):
                dev.detach_kernel_driver(0)
        except (NotImplementedError, usb.core.USBError):
            pass

        try:
            dev.set_configuration()
        except usb.core.USBError:
            pass

        cfg = dev.get_active_configuration()
        intf = cfg[(0, 0)]
        usb.util.claim_interface(dev, intf.bInterfaceNumber)
        ep_out = usb.util.find_descriptor(
            intf,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_OUT,
        )
        if ep_out is None:
            raise UsbTransportError("No USB OUT endpoint")

        self._dev = dev
        self._ep_out = ep_out
        self._intf_num = intf.bInterfaceNumber

    def write(self, data: bytes) -> int:
        if not self._ep_out:
            raise UsbTransportError("USB not open")
        # chunk for small bulk endpoints
        total = 0
        chunk = 64
        for i in range(0, len(data), chunk):
            total += self._ep_out.write(data[i : i + chunk], timeout=5000)
        return total

    def close(self) -> None:
        if self._dev is None:
            return
        try:
            import usb.util

            usb.util.release_interface(self._dev, self._intf_num)
            usb.util.dispose_resources(self._dev)
        except Exception:
            pass
        self._dev = None
        self._ep_out = None


class DryRunTransport:
    def open(self) -> None:
        print("[dry-run] transport open")

    def write(self, data: bytes) -> int:
        print(f"[dry-run] would write {len(data)} bytes")
        preview = data[:120].decode("ascii", errors="replace")
        print(f"[dry-run] preview:\n{preview}")
        return len(data)

    def close(self) -> None:
        print("[dry-run] transport close")
