from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class UsbConfig:
    vendor_id: int
    product_id: int
    libusb_path: str = ""


@dataclass
class BluetoothConfig:
    port: str = "/dev/cu.BlueToothPrinter"
    baudrate: int = 9600
    # macOS: blueutil --connect before each write (Food Chow lab)
    address: str = ""
    settle_seconds: float = 1.5


@dataclass
class AgentConfig:
    api_base: str
    tenant_slug: str
    token: str
    poll_seconds: float
    device_label: str
    transport: str
    usb: UsbConfig
    bluetooth: BluetoothConfig


def _as_int(value: Any) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def load_config(path: str | Path) -> AgentConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    usb_raw = raw.get("usb") or {}
    bt_raw = raw.get("bluetooth") or {}
    return AgentConfig(
        api_base=(raw.get("api_base") or "http://127.0.0.1:8000/api/v1").rstrip("/"),
        tenant_slug=str(raw.get("tenant_slug") or "").strip(),
        token=str(raw.get("token") or "").strip(),
        poll_seconds=float(raw.get("poll_seconds") or 2),
        device_label=str(raw.get("device_label") or "escpos"),
        transport=str(raw.get("transport") or "usb").strip().lower(),
        usb=UsbConfig(
            vendor_id=_as_int(usb_raw.get("vendor_id", 0x0456)),
            product_id=_as_int(usb_raw.get("product_id", 0x0808)),
            libusb_path=str(usb_raw.get("libusb_path") or "").strip(),
        ),
        bluetooth=BluetoothConfig(
            port=str(bt_raw.get("port") or "/dev/cu.BlueToothPrinter").strip(),
            baudrate=int(bt_raw.get("baudrate") or 9600),
            address=str(bt_raw.get("address") or "").strip(),
            settle_seconds=float(bt_raw.get("settle_seconds") or 1.5),
        ),
    )
