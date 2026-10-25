"""Find printers this computer can reach (0.10.x, the Add printer step of the Printers window).

Each finder returns ``[{kind, key, label, detail, likely, choice}]``:

- ``key`` is ``config.printer_key`` of the printer it finds, so the window can tell which are
  already added;
- ``choice`` is the ``printers:`` entry fields to save (transport + its block);
- ``likely`` is False for devices that may not be printers (shown under "Other devices").

The apps run these in a helper child (``--discover usb|network|bluetooth``): a USB or
Bluetooth driver that crashes never takes the menu / tray down. Bluetooth listing needs the
app's Bluetooth permission (macOS asks once, for the app).
"""
from __future__ import annotations

import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterable

PRINTER_PORT = 9100
USB_PRINTER_CLASS = 7
# USB vendors that sell ESC/POS receipt printers whose interface is vendor-specific (0xFF)
# instead of the printer class: HOIN / Food Chow, Winbond (Xprinter and many clones),
# Epson, Star, SNBC, Custom, Citizen, Bixolon, Rongta, Gainscha, Sewoo, GD32 (newer Xprinter).
PRINTER_VENDORS = {
    0x0456, 0x0416, 0x04B8, 0x0519, 0x154F, 0x0DD4, 0x1D90, 0x1504, 0x0FE6, 0x6868, 0x0525,
    0x28E9,
}
# Never printers: hubs, Apple's own, HID (keyboards, mice), audio, video, mass storage.
_SKIP_CLASSES = {3, 1, 9, 14, 8, 0xE0}
_APPLE = 0x05AC


def _usb_key(vendor_id: int, product_id: int) -> str:
    return f"usb:{vendor_id:04x}:{product_id:04x}"


# --- WiFi / Ethernet ------------------------------------------------------------------------


def local_ipv4s() -> list[str]:
    """This computer's own IPv4 addresses on the shop network (no loopback)."""
    found: list[str] = []
    try:  # the address the default route uses (no packet is sent)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out: list[str] = []
    for ip in found:
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local or ip in out:
            continue
        out.append(ip)
    return out


def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def scan_network(
    *,
    port: int = PRINTER_PORT,
    timeout: float = 0.35,
    workers: int = 64,
    own_ips: Iterable[str] | None = None,
    port_open: Callable[[str, int, float], bool] = _port_open,
) -> list[dict[str, Any]]:
    """Every address on this computer's /24 network(s) that answers on the printer port
    (raw ESC/POS, 9100). About 2 s for one network."""
    own = list(own_ips) if own_ips is not None else local_ipv4s()
    hosts: list[str] = []
    for ip in own:
        net = ipaddress.IPv4Network(f"{ip}/24", strict=False)
        # This computer too: a pretend printer (--virtual-printer 0.0.0.0:9100) for tests.
        hosts.extend(str(h) for h in net.hosts() if str(h) not in hosts)
    if not hosts:
        return []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        answers = list(pool.map(lambda h: (h, port_open(h, port, timeout)), hosts))
    found = [h for h, ok in answers if ok]
    found.sort(key=lambda h: tuple(int(x) for x in h.split(".")))
    return [network_choice(h, port, this_computer=h in own) for h in found]


def network_choice(host: str, port: int = PRINTER_PORT, *, this_computer: bool = False) -> dict[str, Any]:
    return {
        "kind": "network",
        "key": f"net:{host.lower()}:{port}",
        "label": f"Printer at {host}" + (" (this computer)" if this_computer else ""),
        "detail": f"WiFi / Ethernet · {host}:{port}",
        "likely": True,
        "choice": {"transport": "network", "network": {"host": host, "port": port, "timeout": 5.0}},
    }


# --- USB --------------------------------------------------------------------------------------


def _usb_string(usb_util, dev, index) -> str:
    if not index:
        return ""
    try:
        return str(usb_util.get_string(dev, index) or "").strip()
    except Exception:  # no permission / device busy: the ids are enough
        return ""


def _interface_classes(dev) -> set[int]:
    classes: set[int] = set()
    try:
        for cfg in dev:
            for intf in cfg:
                classes.add(int(intf.bInterfaceClass))
    except Exception:
        pass
    return classes


def list_usb(libusb_path: str = "", *, find_all: Callable[[], Iterable[Any]] | None = None) -> list[dict[str, Any]]:
    """USB devices that look like receipt printers (printer class, or a known printer vendor),
    then other USB devices (``likely: False``) in case a clone reports nothing useful."""
    usb_util = None
    if find_all is None:
        try:
            import usb.backend.libusb1
            import usb.core
            import usb.util as usb_util
        except ImportError as exc:
            raise RuntimeError("Listing USB printers needs pyusb") from exc
        backend = (
            usb.backend.libusb1.get_backend(find_library=lambda _: libusb_path)
            if libusb_path
            else usb.backend.libusb1.get_backend()
        )
        if backend is None:
            raise RuntimeError("libusb is missing, so USB printers can't be listed")

        def find_all():
            return usb.core.find(find_all=True, backend=backend) or []

    out: list[dict[str, Any]] = []
    for dev in find_all():
        vid, pid = int(dev.idVendor), int(dev.idProduct)
        classes = _interface_classes(dev) | {int(getattr(dev, "bDeviceClass", 0) or 0)}
        if vid == _APPLE:
            continue
        is_printer = USB_PRINTER_CLASS in classes
        if not is_printer and classes & _SKIP_CLASSES and vid not in PRINTER_VENDORS:
            continue
        maker = _usb_string(usb_util, dev, getattr(dev, "iManufacturer", 0)) if usb_util else ""
        product = _usb_string(usb_util, dev, getattr(dev, "iProduct", 0)) if usb_util else ""
        if maker and product and not product.lower().startswith(maker.lower()):
            name = f"{maker} {product}"
        else:
            name = product or maker
        label = name or ("USB printer" if is_printer or vid in PRINTER_VENDORS else "USB device")
        key = _usb_key(vid, pid)
        if any(d["key"] == key for d in out):
            continue  # two identical printers on one computer need their serial (later)
        out.append({
            "kind": "usb",
            "key": key,
            "label": label,
            "detail": f"USB · {vid:04x}:{pid:04x}",
            "likely": is_printer or vid in PRINTER_VENDORS,
            "choice": {"transport": "usb", "usb": {"vendor_id": vid, "product_id": pid}},
        })
    out.sort(key=lambda d: (not d["likely"], d["label"].lower()))
    return out


# --- Bluetooth --------------------------------------------------------------------------------


def bluetooth_choices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``rfcomm_transport.paired_devices()`` rows → choices (macOS: IOBluetooth rfcomm)."""
    out = []
    for dev in devices:
        address = str(dev.get("address") or "").upper()
        if not address:
            continue
        out.append({
            "kind": "bluetooth",
            "key": f"bt:{address}",
            "label": str(dev.get("name") or address),
            "detail": f"Bluetooth · {address}" + (" · connected" if dev.get("connected") else ""),
            "likely": bool(dev.get("is_printer")) or "print" in str(dev.get("name") or "").lower(),
            "choice": {
                "transport": "bluetooth",
                "bluetooth": {"method": "rfcomm", "address": address, "channel": 0, "drain_seconds": 1.0},
            },
        })
    out.sort(key=lambda d: (not d["likely"], d["label"].lower()))
    return out


def list_bluetooth() -> list[dict[str, Any]]:
    import sys

    if sys.platform != "darwin":
        return []  # Windows: COM-port lookup comes with the Windows transports (PLAN.md)
    from meelmate_print.rfcomm_transport import paired_devices

    return bluetooth_choices(paired_devices())


def discover(kind: str, *, libusb_path: str = "") -> list[dict[str, Any]]:
    import sys

    kind = (kind or "").strip().lower()
    if sys.platform == "win32" and kind in ("usb", "bluetooth", "bt"):
        if kind == "usb":
            from meelmate_print.win_usbprint_transport import list_devices
        else:
            from meelmate_print.win_bluetooth_transport import list_devices
        return list_devices()
    if kind == "usb":
        return list_usb(libusb_path)
    if kind in ("network", "wifi", "lan"):
        return scan_network()
    if kind in ("bluetooth", "bt"):
        return list_bluetooth()
    if kind == "system":
        return list_system_printers()
    raise ValueError(f"Unknown printer kind {kind!r} (usb | bluetooth | network | system)")


def list_system_printers() -> list[dict[str, Any]]:
    """Printers added in the computer's settings: CUPS queues on the Mac (Windows spooler
    printers come with the Windows transports, PLAN.md Phase 1)."""
    import sys

    if sys.platform == "win32":
        from meelmate_print.win_spooler_transport import list_printers

        return list_printers()
    from meelmate_print.cups_transport import list_queues

    return list_queues()
