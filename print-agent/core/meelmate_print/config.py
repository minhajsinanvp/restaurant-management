from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

AGENT_VERSION = "1.3.0"
MAIN_PRINTER = "main"  # the printer of a single-printer config (every file before 0.10.0)


@dataclass
class UsbConfig:
    vendor_id: int
    product_id: int
    libusb_path: str = ""
    # 1.2.6, Windows direct USB: give up a write (per 4 KB chunk) / status call after this many
    # seconds instead of waiting for ever on a stuck printer (print-agent.md § Freeze-proof USB).
    write_timeout: float = 10.0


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
class CupsConfig:
    """Mac printer (1.0.0): a System Settings printer queue, printed raw (cups_transport)."""

    queue: str = ""
    timeout: float = 20.0


@dataclass
class WindowsConfig:
    """Windows printer (1.1.0): a Windows Settings printer, printed RAW (win_spooler_transport)."""

    printer: str = ""
    timeout: float = 20.0
    datatype: str = "RAW"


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
    printer_check_seconds: float = 15.0
    # Several printers (0.10.0): this printer's local id in ``printers:`` and its name in
    # the app. A single-printer file is printer "main".
    printer_id: str = MAIN_PRINTER
    name: str = ""
    # Cutter (0.10.x): full | partial | none, and extra lines before each cut (0-8).
    cut: str = "full"
    feed_before_cut: int = 0
    cups: CupsConfig = field(default_factory=CupsConfig)
    windows: WindowsConfig = field(default_factory=WindowsConfig)

    def job_kinds(self) -> list[str]:
        """Kinds this agent asks the server for (``kinds=`` on the poll). ``kot_move``
        (0.5.0, table-moves.md) is only ever sent to agents that list it here; so is
        ``expense_voucher`` (1.2.8, expenses.md)."""
        kinds = ["bill", "kot", "kot_move", "credit_note", "z_report", "expense_voucher", "sales_statement"]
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


def _cut_mode(value: Any) -> str:
    text = str(value or "full").strip().lower()
    return text if text in ("full", "partial", "none") else "full"


def _feed_lines(value: Any) -> int:
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(n, 8))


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


class ConfigError(ValueError):
    pass


def load_config(path: str | Path, printer_id: str | None = None) -> AgentConfig:
    """One printer's config. A ``printers:`` file needs ``printer_id`` unless it lists
    exactly one enabled printer; a single-printer file is printer ``main``."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raw = {}
    entry = pick_printer(raw, printer_id)
    cfg = config_from_raw(printer_raw(raw, entry))
    cfg.printer_id = entry["id"]
    cfg.name = printer_name(entry)
    return cfg


# Ask the server for jobs every second (1.2.2, was 2 s). Apps before 1.2.2 wrote their default
# ``poll_seconds: 2`` into config.yaml on Connect, so a saved 2 means 1 now; any other value
# someone typed is kept.
DEFAULT_POLL_SECONDS = 1.0
_OLD_DEFAULT_POLL_SECONDS = 2.0


def _poll_seconds(value: Any) -> float:
    seconds = float(value or 0)
    if seconds <= 0 or seconds == _OLD_DEFAULT_POLL_SECONDS:
        return DEFAULT_POLL_SECONDS
    return seconds


# Check a working printer every 15 s (1.2.4, was 30 s). Apps before 1.2.4 wrote their default
# ``printer_check_seconds: 30`` into config.yaml on Connect, so a saved 30 means 15 now; 0 (no
# checks) and any other value someone typed are kept.
DEFAULT_PRINTER_CHECK_SECONDS = 15.0
_OLD_DEFAULT_PRINTER_CHECK_SECONDS = 30.0


def _printer_check_seconds(value: Any) -> float:
    if value is None or value == "":
        return DEFAULT_PRINTER_CHECK_SECONDS
    seconds = float(value or 0)
    if seconds == _OLD_DEFAULT_PRINTER_CHECK_SECONDS:
        return DEFAULT_PRINTER_CHECK_SECONDS
    return max(seconds, 0.0)


def _write_timeout(value: Any) -> float:
    """``usb.write_timeout`` (1.2.6): seconds, default 10, kept between 1 and 120."""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return 10.0
    if seconds <= 0:
        return 10.0
    return min(max(seconds, 1.0), 120.0)


def config_from_raw(raw: dict[str, Any]) -> AgentConfig:
    usb_raw = raw.get("usb") or {}
    bt_raw = raw.get("bluetooth") or {}
    net_raw = raw.get("network") or {}
    from meelmate_print.render import paper_cols

    paper_mm = _paper_mm(raw.get("paper"))
    return AgentConfig(
        api_base=(raw.get("api_base") or "http://127.0.0.1:8000/api/v1").rstrip("/"),
        tenant_slug=str(raw.get("tenant_slug") or "").strip(),
        token=str(raw.get("token") or "").strip(),
        poll_seconds=_poll_seconds(raw.get("poll_seconds")),
        heartbeat_seconds=float(raw.get("heartbeat_seconds") or 10),
        agent_id=str(raw.get("agent_id") or "cafe-main").strip().lower(),
        device_label=str(raw.get("device_label") or "escpos"),
        transport=str(raw.get("transport") or "usb").strip().lower(),
        usb=UsbConfig(
            vendor_id=_as_int(usb_raw.get("vendor_id", 0x0456)),
            product_id=_as_int(usb_raw.get("product_id", 0x0808)),
            libusb_path=str(usb_raw.get("libusb_path") or "").strip(),
            write_timeout=_write_timeout(usb_raw.get("write_timeout")),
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
        printer_check_seconds=_printer_check_seconds(raw.get("printer_check_seconds")),
        cut=_cut_mode(raw.get("cut")),
        feed_before_cut=_feed_lines(raw.get("feed_before_cut")),
        cups=CupsConfig(
            queue=str((raw.get("cups") or {}).get("queue") or "").strip(),
            timeout=float((raw.get("cups") or {}).get("timeout") or 20.0),
        ),
        windows=WindowsConfig(
            printer=str((raw.get("windows") or {}).get("printer") or "").strip(),
            timeout=float((raw.get("windows") or {}).get("timeout") or 20.0),
            datatype=str((raw.get("windows") or {}).get("datatype") or "RAW").strip().upper(),
        ),
    )


# --- several printers (0.10.0, print-agent.md § Several printers) ----------------------
#
# config.yaml keeps the connection (server, token, this computer's agent_id) at the top and
# one entry per printer under ``printers:``. Each printer is its own print app to MeelMate
# (own agent_id), so Superadmin → Printers lists and routes it like any other.

# Top-level keys every printer shares. ``branch`` is also allowed per printer.
SHARED_KEYS = (
    "api_base", "tenant_slug", "token", "poll_seconds", "heartbeat_seconds",
    "printer_check_seconds", "branch",
)
# Keys a single-printer file keeps at the top that belong to its printer.
PRINTER_KEYS = (
    "transport", "usb", "bluetooth", "network", "device_label", "paper", "cols", "print_qr",
    "stations", "cash_drawer", "kot_layout", "cut", "feed_before_cut", "cups", "windows",
)
# Entry keys that are about the app, not the agent.
_ENTRY_ONLY = ("id", "name", "enabled")
# Old generic device labels, not names a person chose.
_GENERIC_LABELS = {"", "escpos", "foodchow-auto", "usb-printer", "bluetooth-printer", "test"}


def slug(value: Any, limit: int = 48) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")[:limit].strip("-")


def clean_agent_id(value: Any) -> str:
    """An agent_id as the server stores it (slug: a-z 0-9 _ -). Valid ids pass unchanged."""
    return re.sub(r"[^a-z0-9_-]+", "-", str(value or "").strip().lower()).strip("-")[:64].strip("-")


def has_printers_list(raw: dict) -> bool:
    return isinstance(raw.get("printers"), list)


def legacy_printer(raw: dict) -> dict[str, Any]:
    """A single-printer file as a ``printers:`` entry (id ``main``)."""
    entry: dict[str, Any] = {"id": MAIN_PRINTER}
    for key in PRINTER_KEYS:
        if key in raw:
            entry[key] = raw[key]
    entry["name"] = default_printer_name(entry)
    if raw.get("agent_id"):
        entry["agent_id"] = raw["agent_id"]
    return entry


def printer_entries(raw: dict) -> list[dict[str, Any]]:
    """Every printer in the config, enabled or not. A single-printer file is one ``main``
    printer; an empty ``printers: []`` is none (connected, no printer added yet)."""
    if not has_printers_list(raw):
        return [legacy_printer(raw)]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw["printers"]:
        if not isinstance(item, dict):
            continue
        pid = slug(item.get("id"))
        if not pid or pid in seen:
            continue
        seen.add(pid)
        out.append({**item, "id": pid})
    return out


def enabled_printers(raw: dict) -> list[dict[str, Any]]:
    return [p for p in printer_entries(raw) if p.get("enabled", True) is not False]


def pick_printer(raw: dict, printer_id: str | None) -> dict[str, Any]:
    entries = printer_entries(raw)
    if printer_id:
        for entry in entries:
            if entry["id"] == slug(printer_id):
                return entry
        known = ", ".join(e["id"] for e in entries) or "none"
        raise ConfigError(f"No printer {printer_id!r} in config.yaml (printers: {known})")
    usable = [e for e in entries if e.get("enabled", True) is not False]
    if len(usable) == 1:
        return usable[0]
    if not usable:
        raise ConfigError("No printer in config.yaml yet. Add one in the MeelMate Print app.")
    ids = ", ".join(e["id"] for e in usable)
    raise ConfigError(f"config.yaml has several printers ({ids}): choose one with --printer <id>")


def base_agent_id(raw: dict) -> str:
    """This computer's agent_id (Connect sets it; the first printer uses it)."""
    return clean_agent_id(raw.get("agent_id")) or "cafe-main"


def printer_agent_id(raw: dict, entry: dict) -> str:
    """The entry's own agent_id, else ``<computer>-<printer id>``."""
    own = clean_agent_id(entry.get("agent_id"))
    if own:
        return own
    if entry.get("id") == MAIN_PRINTER and not has_printers_list(raw):
        return base_agent_id(raw)
    return f"{base_agent_id(raw)}-{entry.get('id')}"[:64].strip("-")


def printer_raw(raw: dict, entry: dict) -> dict[str, Any]:
    """Shared top-level keys + the printer's own keys: what ``config_from_raw`` reads."""
    if not has_printers_list(raw):
        merged = dict(raw)  # unchanged: a single-printer file behaves exactly as before
    else:
        merged = {key: raw[key] for key in SHARED_KEYS if key in raw}
        merged.update({k: v for k, v in entry.items() if k not in _ENTRY_ONLY})
        # Superadmin and the POS show device_label as the printer's name.
        merged["device_label"] = printer_name(entry)[:120]
    merged["agent_id"] = printer_agent_id(raw, entry)
    return merged


def printer_signature(raw: dict, entry: dict) -> str:
    """Changes when anything that printer's agent reads changes (restart only that one)."""
    data = {**printer_raw(raw, entry), "name": printer_name(entry)}
    return json.dumps(data, sort_keys=True, default=str)


def default_printer_name(entry: dict) -> str:
    label = str(entry.get("device_label") or "").strip()
    if label.lower() not in _GENERIC_LABELS and not re.fullmatch(r"[\d.]+:\d+", label):
        return label[:60]
    transport = str(entry.get("transport") or "").lower()
    return {
        "usb": "USB printer",
        "bluetooth": "Bluetooth printer",
        "bt": "Bluetooth printer",
        "network": "Network printer",
        "wifi": "Network printer",
        "cups": "Mac printer",
        "windows": "Windows printer",
    }.get(transport, "Printer")


def printer_name(entry: dict) -> str:
    return str(entry.get("name") or "").strip()[:60] or default_printer_name(entry)


def printer_key(entry: dict) -> str:
    """Which physical printer an entry drives ("" = none chosen): the same one can't be
    added twice."""
    transport = str(entry.get("transport") or "").lower()
    if transport == "usb":
        usb = entry.get("usb") or {}
        try:
            return f"usb:{_as_int(usb.get('vendor_id', 0x0456)):04x}:{_as_int(usb.get('product_id', 0x0808)):04x}"
        except (TypeError, ValueError):
            return "usb:?"
    if transport in ("bluetooth", "bt", "serial"):
        bt = entry.get("bluetooth") or {}
        address = str(bt.get("address") or "").strip().upper().replace("-", ":")
        return f"bt:{address or bt.get('port') or '?'}"
    if transport in ("network", "wifi"):
        net = entry.get("network") or {}
        return f"net:{str(net.get('host') or '').strip().lower()}:{int(net.get('port') or 9100)}"
    if transport == "cups":
        return f"cups:{str((entry.get('cups') or {}).get('queue') or '').strip()}"
    if transport == "windows":
        return f"win:{str((entry.get('windows') or {}).get('printer') or '').strip()}"
    return ""


def duplicate_of(raw: dict, entry: dict, *, ignore_id: str = "") -> dict | None:
    key = printer_key(entry)
    if not key:
        return None
    for other in printer_entries(raw):
        if other["id"] != ignore_id and printer_key(other) == key:
            return other
    return None


def new_printer_id(raw: dict, name: str) -> str:
    taken = {e["id"] for e in printer_entries(raw)} if has_printers_list(raw) else set()
    base = slug(name, 32) or "printer"
    pid, n = base, 2
    while pid in taken:
        pid, n = f"{base}-{n}", n + 1
    return pid


def new_agent_id(raw: dict, printer_id: str) -> str:
    """The first printer takes this computer's agent_id (the row Superadmin already knows
    from Connect, and the one a migrated file already uses); others ``<computer>-<id>``."""
    base = base_agent_id(raw)
    taken = {printer_agent_id(raw, e) for e in printer_entries(raw)} if has_printers_list(raw) else set()
    if base not in taken:
        return base
    candidate, n = f"{base}-{printer_id}"[:64].strip("-"), 2
    while candidate in taken:
        candidate, n = f"{base}-{printer_id}-{n}"[:64].strip("-"), n + 1
    return candidate


def with_printers_list(raw: dict) -> dict[str, Any]:
    """Move a single-printer file to ``printers:`` (other keys kept). Its printer keeps the
    computer's agent_id, so what Superadmin set for it stays. No printer chosen yet →
    ``printers: []``."""
    if has_printers_list(raw):
        return dict(raw)
    entry = legacy_printer(raw)
    out = {k: v for k, v in raw.items() if k not in PRINTER_KEYS}
    transport = str(entry.get("transport") or "none").lower()
    if transport in ("", "none"):
        out["printers"] = []
        return out
    entry["agent_id"] = base_agent_id(raw)
    out["printers"] = [entry]
    return out


def add_printer(raw: dict, entry: dict) -> tuple[dict, dict]:
    """Append a printer (id + agent_id filled in). Returns (new raw, the stored entry).
    Raises ConfigError when that physical printer is already in the list."""
    out = with_printers_list(raw)
    twin = duplicate_of(out, entry)
    if twin is not None:
        raise ConfigError(f"That printer is already added as {printer_name(twin)!r}.")
    rest = {k: v for k, v in entry.items() if k not in ("id", "name", "agent_id")}
    name = printer_name(entry)
    pid = new_printer_id(out, name)
    agent_id = clean_agent_id(entry.get("agent_id")) or new_agent_id(out, pid)
    stored = {"id": pid, "name": name, "agent_id": agent_id, **rest}
    out["printers"] = [*out["printers"], stored]
    return out, stored


def update_printer(raw: dict, printer_id: str, changes: dict) -> dict:
    """Merge ``changes`` into one printer (its id and agent_id never change, so Superadmin
    keeps its ticks when the connection is swapped). None removes a key."""
    out = with_printers_list(raw)
    found = False
    items = []
    for entry in printer_entries(out):
        if entry["id"] == printer_id:
            found = True
            entry = dict(entry)
            for key, value in changes.items():
                if key in ("id", "agent_id"):
                    continue
                if value is None:
                    entry.pop(key, None)
                else:
                    entry[key] = value
            twin = duplicate_of(out, entry, ignore_id=printer_id)
            if twin is not None:
                raise ConfigError(f"That printer is already added as {printer_name(twin)!r}.")
        items.append(entry)
    if not found:
        raise ConfigError(f"No printer {printer_id!r} in config.yaml")
    out["printers"] = items
    return out


def remove_printer(raw: dict, printer_id: str) -> dict:
    out = with_printers_list(raw)
    out["printers"] = [e for e in printer_entries(out) if e["id"] != printer_id]
    return out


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
