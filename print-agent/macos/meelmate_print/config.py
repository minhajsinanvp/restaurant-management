from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

AGENT_VERSION = "0.8.0"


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
    # 0.5.1: "file" = write the cu node; "rfcomm" = IOBluetooth channel (rfcomm_transport).
    method: str = "file"
    channel: int = 0  # rfcomm only; 0 = SDP lookup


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
    # Paper: 58 (32 cols, default) or 80 (48 cols, Font A). ``cols`` overrides.
    paper_mm: int = 58
    cols: int = 32
    # An explicit ``cols:`` in config.yaml (16-64), else None. It still wins over a paper set
    # in Superadmin (0.8.0, print-agent.md § Paper from superadmin).
    cols_override: int | None = None
    # Native ESC/POS QR (GS ( k) for UPI on open bills. Off for printers without QR.
    print_qr: bool = True
    # Station routing (0.4.0): codes from Admin -> Printer -> Stations. Empty = print
    # everything no other live station agent serves (single-printer cafes).
    stations: list[str] = field(default_factory=list)
    branch: str = ""  # optional branch code (multi-branch shops)
    # Accept drawer kicks (drawer cable plugged into this printer).
    cash_drawer: bool = True
    # Per-station KOT layout: {"default": {...}, "bar": {...}} (render.KOT_LAYOUT_DEFAULTS)
    kot_layout: dict = field(default_factory=dict)
    # Printer check while idle (0.6.0) -> printer_status in the heartbeat. 0 = off.
    printer_check_seconds: float = 30.0

    def job_kinds(self) -> list[str]:
        """Kinds this agent asks the server for (``kinds=`` on the poll). ``kot_move``
        (0.5.0, table-moves.md) is only ever sent to agents that list it here."""
        kinds = ["bill", "kot", "kot_move", "credit_note", "z_report"]
        if self.cash_drawer:
            kinds.append("drawer_kick")
        return kinds


def _as_int(value: Any) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def _paper_mm(value: Any) -> int:
    text = str(value or "58").lower().replace("mm", "").strip()
    return 80 if text.startswith(("7", "8")) else 58


def _cols_override(value: Any) -> int | None:
    """``cols:`` from config.yaml when it is one ``render.paper_cols`` accepts (16-64)."""
    if not value:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 16 <= n <= 64 else None


def server_paper(value: Any) -> int | None:
    """Heartbeat ``paper_mm`` from Superadmin: 58 / 80, else None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value in (58, 80) else None


def effective_paper(cfg: AgentConfig, paper_mm: Any = None) -> tuple[int, int]:
    """(paper mm, columns) to print with. A Superadmin paper (58 / 80) wins over ``paper:``
    in config; columns follow it (32 / 48) unless config has an explicit ``cols:``. No
    Superadmin paper -> the config as before."""
    from meelmate_print.render import paper_cols

    paper = server_paper(paper_mm)
    if paper is None:
        return cfg.paper_mm, cfg.cols
    return paper, cfg.cols_override or paper_cols(paper)


def _codes(value: Any) -> list[str]:
    """``[kitchen, bar]`` or ``"kitchen, bar"`` -> ["kitchen", "bar"] (lower-case slugs)."""
    if isinstance(value, str):
        value = value.split(",")
    out: list[str] = []
    for raw in value or []:
        code = "-".join(str(raw or "").strip().lower().split())
        if code and code not in out:
            out.append(code)
    return out


def load_config(path: str | Path) -> AgentConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    usb_raw = raw.get("usb") or {}
    bt_raw = raw.get("bluetooth") or {}
    net_raw = raw.get("network") or {}
    from meelmate_print.render import paper_cols

    paper_mm = _paper_mm(raw.get("paper"))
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
            method=str(bt_raw.get("method") or "file").strip().lower(),
            channel=int(bt_raw.get("channel") or 0),
        ),
        network=NetworkConfig(
            host=str(net_raw.get("host") or "").strip(),
            port=int(net_raw.get("port") or 9100),
            timeout=float(net_raw.get("timeout") or 5.0),
        ),
        paper_mm=paper_mm,
        cols=paper_cols(paper_mm, raw.get("cols")),
        cols_override=_cols_override(raw.get("cols")),
        print_qr=bool(raw.get("print_qr", True)),
        stations=_codes(raw.get("stations")),
        branch=str(raw.get("branch") or "").strip().lower(),
        cash_drawer=bool(raw.get("cash_drawer", True)),
        kot_layout=raw.get("kot_layout") if isinstance(raw.get("kot_layout"), dict) else {},
        printer_check_seconds=float(raw.get("printer_check_seconds", 30) or 0),
    )


def read_raw(path: str | Path) -> dict[str, Any]:
    """The yaml as a dict (the Mac app edits keys in place and keeps the rest)."""
    p = Path(path)
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def write_raw(path: str | Path, data: dict[str, Any]) -> None:
    """Atomic write, owner-only (the file holds the shop token)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(
        "# MeelMate Print config - written by the app (never share: holds the shop token)\n"
        + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    tmp.chmod(0o600)
    tmp.replace(p)
