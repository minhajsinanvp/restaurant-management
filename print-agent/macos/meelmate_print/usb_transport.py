"""USB ESC/POS transport (Food Chow / generic USB printer class)."""
from __future__ import annotations

import time

from meelmate_print.config import UsbConfig


class UsbTransportError(RuntimeError):
    pass


_ACCESS_HINT = (
    "USB Access denied — another program is using the printer. "
    "Open MeelMate Print → Stop, unplug/replug USB, then try again. "
    "(Do not run Test Print while the background agent is running.)"
)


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

        last_err: Exception | None = None
        for attempt in range(2):
            try:
                self._open_once(usb, backend)
                return
            except usb.core.USBError as exc:
                last_err = exc
                self.close()
                # errno 13 = LIBUSB_ERROR_ACCESS (busy / permissions)
                if getattr(exc, "errno", None) == 13 or "Access denied" in str(exc):
                    if attempt == 0:
                        time.sleep(0.8)
                        continue
                    raise UsbTransportError(_ACCESS_HINT) from exc
                raise UsbTransportError(str(exc)) from exc
            except UsbTransportError:
                raise
            except Exception as exc:
                raise UsbTransportError(str(exc)) from exc
        if last_err:
            raise UsbTransportError(str(last_err)) from last_err

    def _open_once(self, usb, backend) -> None:
        import usb.util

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
        intf_num = intf.bInterfaceNumber

        try:
            usb.util.claim_interface(dev, intf_num)
        except usb.core.USBError:
            # Another handle may be half-open — release & retry once inside this open
            try:
                usb.util.release_interface(dev, intf_num)
            except Exception:
                pass
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
            time.sleep(0.4)
            # re-find after dispose
            dev = usb.core.find(
                idVendor=self.cfg.vendor_id,
                idProduct=self.cfg.product_id,
                backend=backend,
            )
            if dev is None:
                raise UsbTransportError(_ACCESS_HINT)
            try:
                dev.set_configuration()
            except usb.core.USBError:
                pass
            cfg = dev.get_active_configuration()
            intf = cfg[(0, 0)]
            intf_num = intf.bInterfaceNumber
            usb.util.claim_interface(dev, intf_num)

        ep_out = usb.util.find_descriptor(
            intf,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_OUT,
        )
        if ep_out is None:
            raise UsbTransportError("No USB OUT endpoint")

        self._dev = dev
        self._ep_out = ep_out
        self._intf_num = intf_num

    def write(self, data: bytes) -> int:
        if not self._ep_out:
            raise UsbTransportError("USB not open")
        try:
            total = 0
            chunk = 64
            for i in range(0, len(data), chunk):
                total += self._ep_out.write(data[i : i + chunk], timeout=5000)
            return total
        except Exception as exc:
            errno = getattr(exc, "errno", None)
            if errno == 13 or "Access denied" in str(exc):
                raise UsbTransportError(_ACCESS_HINT) from exc
            raise UsbTransportError(str(exc)) from exc

    def probe(self) -> tuple[bool, str]:
        """Printer check (0.6.0): the vendor:product is on the bus (no claim, so it never
        fights an open handle)."""
        ids = f"{self.cfg.vendor_id:#06x}:{self.cfg.product_id:#06x}"
        try:
            import usb.core
            import usb.backend.libusb1

            if self.cfg.libusb_path:
                backend = usb.backend.libusb1.get_backend(
                    find_library=lambda _: self.cfg.libusb_path
                )
            else:
                backend = usb.backend.libusb1.get_backend()
            dev = usb.core.find(
                idVendor=self.cfg.vendor_id, idProduct=self.cfg.product_id, backend=backend
            )
        except Exception as exc:  # pyusb / libusb missing or broken
            return False, f"USB check failed: {exc}"
        if dev is None:
            return False, f"USB printer not found ({ids}). Plug in and power on."
        return True, f"USB {ids}"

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

    def probe(self) -> tuple[bool, str]:
        return True, "dry-run"
