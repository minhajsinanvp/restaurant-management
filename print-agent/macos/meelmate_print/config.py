from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

AGENT_VERSION = "0.2.0"


@dataclass
class UsbConfig:
    vendor_id: int
    product_id: int
    libusb_path: str = ""


@dataclass
class BluetoothConfig:
    port: str = "/dev/cu.BlueToothPrinter"
    baudrate: int = 9600  # unused (jubail-style raw write); kept for yaml compat
    address: str = ""
    settle_seconds: float = 2.0
    drain_seconds: float = 1.0
    force_reconnect: bool = True


@dataclass
class NetworkConfig:
    """WiFi / LAN ESC/POS (jubail: host:9100 raw TCP)."""

    host: str = ""
    port: int = 9100
    timeout: float = 5.0


@dataclass
class AgentConfig:
    api_base: str
    tenant_slug: str
    token: str
    poll_seconds: float
    heartbeat_seconds: float
    agent_id: str
    device_label: str
    transport: str
    usb: UsbConfig
    bluetooth: BluetoothConfig
    network: NetworkConfig


def _as_int(value: Any) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def load_config(path: str | Path) -> AgentConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    usb_raw = raw.get("usb") or {}
    bt_raw = raw.get("bluetooth") or {}
    net_raw = raw.get("network") or {}
    return AgentConfig(
        api_base=(raw.get("api_base") or "http://127.0.0.1:8000/api/v1").rstrip("/"),
        tenant_slug=str(raw.get("tenant_slug") or "").strip(),
        token=str(raw.get("token") or "").strip(),
        poll_seconds=float(raw.get("poll_seconds") or 2),
        heartbeat_seconds=float(raw.get("heartbeat_seconds") or 10),
        agent_id=str(raw.get("agent_id") or "cafe-main").strip().lower(),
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
            settle_seconds=float(bt_raw.get("settle_seconds") or 2.0),
            drain_seconds=float(bt_raw.get("drain_seconds") or 1.0),
            force_reconnect=bool(bt_raw.get("force_reconnect", True)),
        ),
        network=NetworkConfig(
            host=str(net_raw.get("host") or "").strip(),
            port=int(net_raw.get("port") or 9100),
            timeout=float(net_raw.get("timeout") or 5.0),
        ),
    )
