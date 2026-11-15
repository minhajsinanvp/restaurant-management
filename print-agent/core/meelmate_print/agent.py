"""Agent run loop with printer check + status file (agent 0.6.0).

poll → print → ack → heartbeat, as before, plus:
- ``probe()`` the printer every ``printer_check_seconds`` while idle, every
  ``OFFLINE_CHECK_SECONDS`` while it is offline (1.2.2; 2 s since 1.2.4), and learn from each
  job; send ``printer_status`` online | offline | unknown in the heartbeat (print-jobs.md
  § Printer status);
- a job that arrives while the printer is offline fails at once without touching the printer
  (1.2.4, print-agent.md § Offline printer): the POS shows NOT PRINTED in about a second and
  the cashier reprints once the printer is back. Nothing is printed late;
- never exit because the printer is missing: keep heartbeating ``offline`` and keep
  polling, so Admin / POS say *why* nothing prints;
- write ``status.json`` for the Mac menu-bar app (print-agent.md § status.json);
- print on the paper Superadmin set (heartbeat response ``paper_mm``, 0.8.0): it wins over
  ``paper:`` in config from the next job, null goes back to the config (print-agent.md
  § Paper from superadmin);
- 1.2.6 (print-agent.md § Freeze-proof USB + log upload): send ``meta.printer_warning`` (e.g.
  "Paper out?" from the USB status byte; the printer stays online), upload this printer's log
  + the app log when the heartbeat says ``send_log`` or when the app left a restart marker
  (frozen / crashed child). Uploads run on their own thread and never stop printing.

Platform-neutral: the Windows build uses this too.
"""
from __future__ import annotations

import json
import os
import platform
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from meelmate_print.api import PrintApi, PrintApiError
from meelmate_print.config import AGENT_VERSION, AgentConfig, effective_paper, server_paper
from meelmate_print.logship import APP_LOG_NAME, build_log_text, marker_path, read_marker, remove_marker
from meelmate_print.logo import LogoCache
from meelmate_print.network_transport import NetworkTransport
from meelmate_print.printer_check import (
    DLE_EOT,
    DLE_EOT_OFFLINE,
    DLE_EOT_PAPER,
    cover_open,
    first_byte,
    paper_sensor_state,
    sensor_warning,
)
from meelmate_print.render import (
    ESC_BEEP,
    build_check_slip,
    build_test_page,
    escpos_drawer,
    job_paper_mm,
    render_job,
    to_escpos,
)

ONLINE, OFFLINE, UNKNOWN = "online", "offline", "unknown"
# While the printer is offline, check it this often (1.2.2: 3 s, 1.2.4: 2 s) instead of every
# ``printer_check_seconds``: a printer switched back on shows online within ~2 s.
OFFLINE_CHECK_SECONDS = 2.0
# Log upload (1.2.6): after a failed upload wait this long before the next try; a restart
# marker is given up (deleted) after this many failed tries.
LOG_RETRY_SECONDS = 60.0
MARKER_TRIES = 3
# Paper sensor (1.2.6): DLE EOT 4 answer wait. Asked at each printer check, and after each
# printed job when the printer answered last time.
SENSOR_TIMEOUT = 1.0
CHECK_STEPS = ("sensors", "slip", "drawer", "beep", "selfcheck")
# 1.2.7 extras (print-agent.md § 1.2.7 extras).
BACKUP_CONNECT_SECONDS = 3.0  # WiFi backup route: connect wait
BACKUP_CHECK_SECONDS = 60.0  # how often the backup route's reachability is checked
SELF_CHECK_HOUR = 5  # morning self-check: first check after 05:00 local time


def nothing_sent(exc: BaseException) -> bool:
    """1.2.7: True when the transport says not one byte reached the printer (USB not found,
    can't open, 0 bytes taken, network not reachable). Only then may the backup route print."""
    return bool(getattr(exc, "nothing_sent", False))


def backup_key(route: Any) -> tuple[str, int] | None:
    if not isinstance(route, dict) or str(route.get("transport") or "network") != "network":
        return None
    host = str(route.get("host") or "").strip()
    try:
        port = int(route.get("port") or 9100)
    except (TypeError, ValueError):
        return None
    return (host, port) if host and 0 < port < 65536 else None


def _spawn_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="log-upload", daemon=True).start()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def job_label(job: dict) -> str:
    """Short human label for the menu: "KOT 3 · Kitchen", "ADD-ON KOT 2", "Bill INV/25-26/0042"."""
    kind = job.get("kind") or ""
    p = job.get("payload") or {}
    station = job.get("station_name") or p.get("station_name") or ""
    if kind == "kot":
        prefix = {"addon": "ADD-ON ", "cancel": "CANCEL "}.get(p.get("kot_type") or "", "")
        seq = p.get("kot_seq")
        label = f"{prefix}KOT" + (f" {seq}" if seq else "")
    elif kind == "kot_move":
        label = "Table move"
    elif kind == "bill":
        label = "Bill" + (f" {p['invoice_number']}" if p.get("invoice_number") else "")
    elif kind == "credit_note":
        number = p.get("credit_note_number")
        label = "Credit note" + (f" {number}" if number else "")
    elif kind == "z_report":
        label = "Z report" + (f" #{p['number']}" if p.get("number") else "")
    elif kind == "drawer_kick":
        label = "Cash drawer"
    elif kind == "sales_statement":
        label = "Sales statement"
    elif kind == "expense_voucher":
        label = ("Salary voucher" if "SALARY" in str(p.get("title") or "").upper() else "Expense voucher") + (
            f" {p['number']}" if p.get("number") else "")
    else:
        label = kind or "Job"
    return f"{label} · {station}" if station and kind in ("kot", "kot_move") else label


class UnconfiguredTransport:
    """No usable printer in the config (none chosen yet, or e.g. rfcomm without address).
    The agent still heartbeats (Admin sees the app live, printer ``unknown``) but does not
    poll, so it never claims a job another printer could print."""

    unconfigured = True
    mode = "none"

    def __init__(self, reason: str = "No printer chosen. Pick one in the MeelMate Print menu."):
        self.reason = reason

    def open(self) -> None:
        raise RuntimeError(self.reason)

    def write(self, data: bytes) -> int:
        raise RuntimeError(self.reason)

    def close(self) -> None:
        return

    def probe(self) -> tuple[bool, str]:
        return False, self.reason


def offline_job_error(printer_error: str) -> str:
    """Why a job failed without being tried (1.2.4): the printer was offline. ASCII only: it
    goes to the log too, and a Windows console may not be UTF-8."""
    why = (printer_error or "").strip() or "The print app cannot reach the printer."
    if why[-1] not in ".!?":
        why += "."
    return f"Printer offline: {why} Not printed - reprint when the printer is on."


def check_request_path(status_file: str | Path) -> Path:
    """Printer check step asked by the app (1.2.6): ``<id>.check`` = ``{step, nonce}``; run by
    the agent between jobs, like the test page."""
    path = Path(status_file)
    return path.with_name(path.stem + ".check")


def capabilities_path(status_file: str | Path) -> Path:
    """What the printer check found (1.2.6), written by the app, sent in heartbeat meta."""
    path = Path(status_file)
    return path.with_name(path.stem + ".capabilities.json")


def reprint_request_path(status_file: str | Path) -> Path:
    """1.2.7: the app asks for "Reprint last bill" (``<id>.reprint``)."""
    path = Path(status_file)
    return path.with_name(path.stem + ".reprint")


def last_bill_path(status_file: str | Path) -> Path:
    """1.2.7: the last printed BILL job (kept for "Reprint last bill")."""
    path = Path(status_file)
    return path.with_name(path.stem + ".lastbill.json")


def test_request_path(status_file: str | Path) -> Path:
    """The app asks a running agent for a test page by creating this file next to its status
    file (0.10.x): no need to stop the agent, which holds the USB / Bluetooth link."""
    path = Path(status_file)
    return path.with_name(path.stem + ".test")


TRANSPORT_TEST_LABELS = {
    "usb": "USB TEST OK",
    "bluetooth": "BT TEST OK",
    "network": "WIFI TEST OK",
    "dry-run": "DRY-RUN TEST OK",
    "cups": "MAC PRINTER TEST OK",
    "windows": "WINDOWS PRINTER TEST OK",
}


def prints_from_agent_row(data: dict) -> list[str] | None:
    """What the printer prints, from the heartbeat's PrintAgent row, for a server that does
    not send ``prints`` yet (same words as Superadmin, minus "Cash drawer": that needs the
    branch setting only the server knows). None = the row says nothing about routing."""
    routing = data.get("routing")
    if data.get("prints_nothing") or routing == "none":
        return []
    if routing == "all":
        return ["Everything (not set up yet)"]
    stations = data.get("stations")
    if routing != "stations" or not isinstance(stations, list):
        return None
    bills = kot = False
    sections: list[str] = []
    for st in stations:
        if not isinstance(st, dict):
            continue
        bills = bills or bool(st.get("is_receipt"))
        kot = kot or bool(st.get("is_default_kitchen"))
        if not st.get("is_receipt") and not st.get("is_default_kitchen"):
            label = f"KOT: {st.get('name') or st.get('code') or '?'}"
            if label not in sections:
                sections.append(label)
    return [*(["Bills"] if bills else []), *(["KOT"] if kot else []), *sections]


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def status_paper(cfg: AgentConfig, status_file: str | Path | None) -> tuple[int, int]:
    """(paper mm, cols) for the test page / preview helpers: the Superadmin paper the running
    agent last used (its status.json), else the config. A config paper in status.json is
    ignored: config.yaml itself is fresher."""
    data = None
    if status_file:
        try:
            data = json.loads(Path(status_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if isinstance(data, dict) and data.get("paper_from") == "superadmin":
        return effective_paper(cfg, data.get("paper_mm"))
    return cfg.paper_mm, cfg.cols


class Agent:
    def __init__(
        self,
        cfg: AgentConfig,
        transport,
        *,
        api: PrintApi | None = None,
        status_file: str | Path | None = None,
        app: str = "cli",
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = lambda msg: print(msg, flush=True),
        log_file: str | Path | None = None,
        spawn: Callable[[Callable[[], None]], None] = _spawn_thread,
        now: Callable[[], datetime] = datetime.now,
        logos: LogoCache | None = None,
        backup_factory: Callable[..., Any] | None = None,
    ):
        self.cfg = cfg
        self.transport = transport
        self.api = api or PrintApi(cfg)
        self.status_file = Path(status_file) if status_file else None
        self.app = app
        self.clock = clock
        self.sleep = sleep
        self.log = log
        # 1.2.6: this printer's log file (the supervisor's ``printer-<id>.log``); the app log
        # ``print-agent.log`` sits next to it. None = no log upload.
        self.log_file = Path(log_file) if log_file else None
        self.spawn = spawn
        self.now = now  # local wall clock (morning self-check)
        if logos is None:
            folder = (self.status_file.parent.parent / "logo-cache") if self.status_file else None
            logos = LogoCache(folder, log=log)
        self.logos = logos
        self.backup_factory = backup_factory or (
            lambda host, port: NetworkTransport(host, port, timeout=BACKUP_CONNECT_SECONDS)
        )

        self.transport_open = False
        self.printer_status = UNKNOWN
        self.printer_error = ""
        self.printer_name = ""
        self.printer_checked_at: str | None = None
        # 1.2.6: what the printer itself says while it is online ("Paper out?"), "" = nothing.
        self.printer_warning = ""
        # 1.2.6 paper: DLE EOT 4 reading, the server's PaperState, the printer check.
        self.paper_sensor = "no_answer"
        self._sensor_answered = False
        self.saw_near_end = False
        self.paper: dict | None = None
        self.capabilities: dict | None = None
        self._caps_mtime: float | None = None
        self.last_check: dict | None = None
        # 1.2.7 extras, switched per printer in Superadmin (heartbeat response).
        self.backup_route: dict | None = None
        self._backup: Any = None
        self._backup_key: tuple | None = None
        self.backup_ok: bool | None = None
        self._last_backup_check = -1e9
        self.self_check_enabled = False  # an older server says nothing: no self-check
        self.self_check: dict | None = None
        self._self_check_day: date | None = None
        self.kot_buzzer = False
        self.reprint_last_enabled = True
        self.last_bill: dict | None = None
        self.last_reprint: dict | None = None
        self.setup: dict | None = None
        self.api_ok = False
        self.api_error = ""
        self.shop: dict | None = None
        self.last_job: dict | None = None
        self.state = "starting"
        self.error = ""
        # Paper from Superadmin (58 | 80), None = config ``paper:`` (0.8.0).
        self.server_paper_mm: int | None = None
        # What Superadmin set this printer to print (heartbeat ``prints`` / ``routing``,
        # 0.10.x): the app shows it read-only. None = not heard from the server yet.
        self.prints: list[str] | None = None
        self.routing = ""
        self.last_test: dict | None = None

        self._last_hb = -1e9
        self._last_check = -1e9
        self._hb_due = True

        # Log upload (1.2.6).
        self._log_requested = False  # heartbeat said send_log
        self._marker: dict | None = None  # {"reason", "path"} from a restart marker
        self._marker_tries = 0
        self._upload_busy = False
        self._next_upload_at = -1e9
        self._requested_done_at = -1e9
        self.last_log_upload: dict | None = None

    # --- printer ------------------------------------------------------------

    def _set_printer(self, ok: bool, detail: str) -> None:
        status = ONLINE if ok else OFFLINE
        if status != self.printer_status:
            self.log(f"printer {status}" + (f": {detail}" if not ok else f" ({detail})"))
            self._hb_due = True  # tell Admin / POS now, not at the next heartbeat tick
        self.printer_status = status
        self.printer_error = "" if ok else detail[:200]
        if ok and detail:
            self.printer_name = detail[:80]
        self.printer_checked_at = now_iso()
        self._last_check = self.clock()

    def _ensure_open(self) -> None:
        if not self.transport_open:
            self.transport.open()
            self.transport_open = True

    def _drop_transport(self) -> None:
        try:
            self.transport.close()
        except Exception:
            pass
        self.transport_open = False

    @property
    def unconfigured(self) -> bool:
        return bool(getattr(self.transport, "unconfigured", False))

    def check_printer(self) -> None:
        if self.unconfigured:
            if self.printer_status != UNKNOWN:
                self._hb_due = True
            self.printer_status, self.printer_error = UNKNOWN, self.transport.reason[:200]
            self.printer_checked_at = now_iso()
            self._last_check = self.clock()
            return
        try:
            self._ensure_open()
            ok, detail = self.transport.probe()
        except Exception as exc:
            ok, detail = False, str(exc)
        if not ok:
            self._drop_transport()
            self._set_paper_sensor("no_answer")
        else:
            self.read_paper_sensor()
        self._refresh_warning(ok)
        self._set_printer(ok, detail)

    # --- paper sensor (1.2.6) ---------------------------------------------------------

    def _query(self, command: bytes) -> Any:
        """Ask the printer (DLE EOT); None on transports that can't read or on any error."""
        query = getattr(self.transport, "query_status", None)
        if query is None or self.unconfigured:
            return None
        try:
            return query(command, SENSOR_TIMEOUT)
        except Exception:
            return None

    def _set_paper_sensor(self, state: str) -> None:
        if state != self.paper_sensor:
            self.log(f"paper sensor: {state}")
            self._hb_due = True
        self.paper_sensor = state
        self._sensor_answered = state != "no_answer"
        if state == "near_end":
            self.saw_near_end = True

    def read_paper_sensor(self) -> str:
        """DLE EOT 4 → paper_sensor. Never raises, never fails a job."""
        try:
            self._set_paper_sensor(paper_sensor_state(self._query(DLE_EOT_PAPER)))
        except Exception:
            self._set_paper_sensor("no_answer")
        return self.paper_sensor

    def _refresh_warning(self, ok: bool = True) -> None:
        if not ok:
            self._set_warning("")
            return
        parts = []
        lpt = str(getattr(self.transport, "warning", "") or "")
        paper = sensor_warning(self.paper_sensor)
        if paper:
            parts.append(paper)
        if lpt and not (self._sensor_answered and lpt.startswith("Paper")):
            parts.append(lpt)  # the DLE EOT answer wins for paper; LPT still tells the cover
        self._set_warning(" · ".join(parts))

    def _set_warning(self, warning: str) -> None:
        warning = warning[:120]
        if warning != self.printer_warning:
            self.log(f"printer warning: {warning}" if warning else "printer warning cleared")
            self._hb_due = True
        self.printer_warning = warning

    # --- paper --------------------------------------------------------------

    @property
    def paper_mm(self) -> int:
        """Paper the app prints on now: Superadmin's, else config."""
        return effective_paper(self.cfg, self.server_paper_mm)[0]

    @property
    def cols(self) -> int:
        """Columns for that paper; an explicit ``cols:`` in config still wins."""
        return effective_paper(self.cfg, self.server_paper_mm)[1]

    @property
    def paper_from(self) -> str:
        return "superadmin" if self.server_paper_mm is not None else "config"

    def _apply_server_paper(self, data: Any) -> None:
        """Heartbeat response ``paper_mm``: 58 / 80 → print on it from the next job; null →
        back to config. A missing key (older server) or another value changes nothing."""
        if not isinstance(data, dict) or "paper_mm" not in data:
            return
        value = data["paper_mm"]
        paper = server_paper(value)
        if paper is None and value is not None:
            return
        if paper == self.server_paper_mm:
            return
        self.server_paper_mm = paper
        source = "from Superadmin" if paper is not None else "from config"
        # ASCII arrow: a Windows console / redirected log may not be UTF-8.
        self.log(f"paper -> {self.paper_mm}mm ({source}), {self.cols} cols")
        self._hb_due = True  # report the paper now in meta.paper_mm, not 10 s later

    # --- server -------------------------------------------------------------

    def heartbeat(self) -> None:
        self._last_hb = self.clock()
        self._hb_due = False
        mode = getattr(self.transport, "mode", "") or self.cfg.transport
        caps = self.heartbeat_capabilities()
        try:
            data = self.api.heartbeat(
                agent_id=self.cfg.agent_id,
                device_label=self.cfg.device_label,
                transport=mode,
                os_name=platform.system().lower() or "unknown",
                agent_version=AGENT_VERSION,
                printer_status=self.printer_status,
                meta={
                    "poll_seconds": self.cfg.poll_seconds,
                    "printer_name": self.printer_name,
                    "printer_error": self.printer_error,
                    # 1.2.6: a warning while online ("Paper out?"); "" = none.
                    "printer_warning": self.printer_warning,
                    "paper_sensor": self.paper_sensor,
                    **({"capabilities": caps} if caps else {}),
                    # 1.2.7: main / WiFi backup route, last morning self-check.
                    "route_ok": {"main": self.printer_status == ONLINE,
                                 "backup": self.backup_ok if self.backup_transport() else None},
                    **({"self_check": self.self_check} if self.self_check else {}),
                    "printer_checked_at": self.printer_checked_at,
                    "app": self.app,
                    "paper_mm": self.paper_mm,
                    # 0.10.0: several printers per computer — Superadmin groups them.
                    "printer_id": self.cfg.printer_id,
                    "computer": platform.node().split(".")[0][:64],
                },
            )
        except PrintApiError as exc:
            if self.api_ok or self.api_error != str(exc):
                self.log(f"  heartbeat failed: {exc}")
            self.api_ok, self.api_error = False, str(exc)
            return
        if not self.api_ok:
            self.log(f"  heartbeat ok agent_id={self.cfg.agent_id} printer={self.printer_status}")
        self.api_ok, self.api_error = True, ""
        if isinstance(data, dict) and isinstance(data.get("shop"), dict):
            self.shop = {
                "name": str(data["shop"].get("name") or ""),
                "slug": str(data["shop"].get("slug") or ""),
            }
        self._apply_server_paper(data)
        if isinstance(data, dict):
            prints = data.get("prints")
            if not isinstance(prints, list):
                prints = prints_from_agent_row(data)  # server older than 2026-10-25
            if isinstance(prints, list):
                self.prints = [str(x)[:60] for x in prints][:20]
            self.routing = str(data.get("routing") or "")[:16]
            if "paper" in data:  # 1.2.6: PaperState | null (null = warning off)
                paper = data.get("paper")
                self.paper = paper if isinstance(paper, dict) else None
            self._apply_extras(data)
            # 1.2.6: Superadmin asked for the log. Once per ask: the upload clears the ask on
            # the server; a "true" right after our upload (server not caught up) is ignored.
            wants = data.get("send_log") is True
            if wants and not self._log_requested and self.clock() - self._requested_done_at >= LOG_RETRY_SECONDS:
                self._log_requested = True
                self.log("server asked for the log")
            elif not wants:
                self._log_requested = False

    def _apply_extras(self, data: dict) -> None:
        """1.2.7 switches from the heartbeat response; a missing key changes nothing."""
        if "backup_route" in data:
            route = data.get("backup_route")
            route = route if backup_key(route) else None
            if route != self.backup_route:
                self.log(f"WiFi backup route: {backup_key(route) or 'off'}")
                self._last_backup_check = -1e9
            self.backup_route = route
        if "self_check_enabled" in data:
            self.self_check_enabled = data.get("self_check_enabled") is True
        if "kot_buzzer" in data:
            self.kot_buzzer = data.get("kot_buzzer") is True
        if "reprint_last_enabled" in data:
            self.reprint_last_enabled = data.get("reprint_last_enabled") is not False
        if "setup" in data:
            setup = data.get("setup")
            self.setup = setup if isinstance(setup, dict) else None

    # --- WiFi backup route (1.2.7) ----------------------------------------------------

    def backup_transport(self) -> Any:
        key = backup_key(self.backup_route)
        if key is None:
            self._backup, self._backup_key, self.backup_ok = None, None, None
            return None
        main = (self.cfg.network.host, int(self.cfg.network.port)) if self.cfg.transport in ("network", "wifi") else None
        if key == main:
            return None  # the "backup" is the main route itself
        if key != self._backup_key:
            try:
                self._backup = self.backup_factory(*key)
            except Exception as exc:
                self.log(f"WiFi backup route unusable: {exc}")
                self._backup = None
            self._backup_key = key
        return self._backup

    def check_backup(self, force: bool = False) -> bool | None:
        backup = self.backup_transport()
        if backup is None:
            return None
        if not force and self.clock() - self._last_backup_check < BACKUP_CHECK_SECONDS:
            return self.backup_ok
        self._last_backup_check = self.clock()
        try:
            ok = bool(backup.probe()[0])
        except Exception:
            ok = False
        if ok != self.backup_ok:
            self.log(f"WiFi backup {'reachable' if ok else 'not reachable'}")
            self._hb_due = True
        self.backup_ok = ok
        return ok

    def _send(self, data: bytes, *, main_down: str = "") -> tuple[str, int]:
        """Send to the main route; when it fails before any byte was accepted and a WiFi backup
        route is on, send the same bytes there. Returns (route, bytes). Raises when not printed.
        ``main_down``: the main route is known offline (skip it, same as nothing sent)."""
        error = main_down
        if not main_down:
            try:
                self._ensure_open()
            except Exception as exc:
                exc.nothing_sent = True
                error, sent_nothing, first = str(exc), True, exc
            else:
                try:
                    return "main", self.transport.write(data)
                except Exception as exc:
                    error, sent_nothing, first = str(exc), nothing_sent(exc), exc
            self._drop_transport()
            self._set_printer(False, error)
        else:
            sent_nothing, first = True, RuntimeError(main_down)
        backup = self.backup_transport()
        if backup is None or not sent_nothing:
            raise first
        try:
            n = backup.write(data)
        except Exception as exc:
            self.backup_ok = False
            self._hb_due = True
            raise RuntimeError(f"{error} WiFi backup failed too: {exc}") from exc
        if self.backup_ok is not True:
            self._hb_due = True
        self.backup_ok = True
        self.log("  printed on the WiFi backup route")
        return "backup", n

    # --- morning self-check (1.2.7) ----------------------------------------------------

    def self_check_due(self) -> bool:
        if not self.self_check_enabled or self.unconfigured:
            return False
        now = self.now()
        return now.hour >= SELF_CHECK_HOUR and self._self_check_day != now.date()

    def run_self_check(self) -> dict:
        """Printer + sensors + WiFi backup, no paper. Plain-word problems for Admin / the tray."""
        self._self_check_day = self.now().date()
        problems: list[str] = []
        self.check_printer()
        if self.printer_status != ONLINE:
            problems.append("Printer not found" if "not found" in self.printer_error.lower() else "Printer not reachable")
        else:
            if self.paper_sensor == "out":
                problems.append("Paper out")
            elif self.paper_sensor == "near_end":
                problems.append("Paper low")
            cover = cover_open(self._query(DLE_EOT_OFFLINE)) if self._sensor_answered else None
            if cover or (cover is None and "cover" in self.printer_warning.lower()):
                problems.append("Cover open")
        if self.check_backup(force=True) is False:
            problems.append("WiFi backup not reachable")
        self.self_check = {"at": now_iso(), "ok": not problems, "problems": problems}
        self.log(f"self-check: {'ok' if not problems else ', '.join(problems)}")
        self._hb_due = True
        return self.self_check

    # --- reprint last bill (1.2.7) -----------------------------------------------------

    def load_last_bill(self) -> None:
        if not self.status_file:
            return
        try:
            data = json.loads(last_bill_path(self.status_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get("job"), dict):
            self.last_bill = data

    def save_last_bill(self, job: dict) -> None:
        self.last_bill = {"job": job, "at": now_iso(), "label": job_label(job)}
        if self.status_file:
            try:
                write_json_atomic(last_bill_path(self.status_file), self.last_bill)
            except OSError as exc:
                self.log(f"last bill file: {exc}")

    def handle_reprint_request(self) -> bool:
        if not self.status_file:
            return False
        request = reprint_request_path(self.status_file)
        if not request.exists():
            return False
        try:
            request.unlink()
        except OSError:
            pass
        result: dict[str, Any] = {"ok": False, "error": ""}
        try:
            if not self.reprint_last_enabled:
                raise RuntimeError("Reprint last bill is switched off for this printer.")
            if not self.last_bill:
                raise RuntimeError("No bill printed on this printer yet.")
            job = self.last_bill["job"]
            self.log(f"reprint last bill {job.get('id')}")
            logo = self.logos.raster((job.get("payload") or {}).get("logo"), self.paper_mm)
            data = render_job(job, cols=self.cols, qr=self.cfg.print_qr, kot_layout=self.cfg.kot_layout,
                              cut=self.cfg.cut, feed_before_cut=self.cfg.feed_before_cut,
                              logo=logo, reprint=True)
            self._send(data)
            result.update(ok=True, job_id=str(job.get("id") or ""), label=self.last_bill.get("label") or "")
            try:
                self.api.reprint_event(agent_id=self.cfg.agent_id, job_id=str(job.get("id") or ""))
            except Exception as exc:  # the slip printed; the Activity line is best effort
                self.log(f"  reprint event failed: {exc}")
        except Exception as exc:
            result["error"] = str(exc)[:300]
            self.log(f"  reprint failed: {exc}")
        result["at"] = now_iso()
        self.last_reprint = result
        self.write_status()
        return True

    def load_capabilities(self) -> dict | None:
        """The app's ``<id>.capabilities.json`` (printer check), re-read when it changes."""
        if not self.status_file:
            return None
        path = capabilities_path(self.status_file)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self.capabilities, self._caps_mtime = None, None
            return None
        if mtime != self._caps_mtime:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            self.capabilities = data if isinstance(data, dict) else None
            self._caps_mtime = mtime
        return self.capabilities

    def heartbeat_capabilities(self) -> dict | None:
        caps = self.load_capabilities()
        if not caps:
            return None
        caps = dict(caps)
        if self.saw_near_end and caps.get("paper_sensor") in ("out_only", "unknown", None):
            caps["paper_sensor"] = "near_end"  # seen working since the check
        return caps

    # --- printer check steps (1.2.6) -----------------------------------------------

    def handle_check_request(self) -> bool:
        """Run one printer check step the app asked for (``<id>.check``), between jobs."""
        if not self.status_file:
            return False
        request = check_request_path(self.status_file)
        if not request.exists():
            return False
        try:
            ask = json.loads(request.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ask = {}
        try:
            request.unlink()
        except OSError:
            pass
        if not isinstance(ask, dict):
            ask = {}
        step = str(ask.get("step") or "")
        result: dict[str, Any] = {"nonce": str(ask.get("nonce") or ""), "step": step, "ok": False, "error": ""}
        self.log(f"printer check: {step}")
        try:
            if step not in CHECK_STEPS:
                raise RuntimeError(f"Unknown check step {step!r}")
            if self.unconfigured:
                raise RuntimeError(self.transport.reason)
            if step == "selfcheck":
                result["self_check"] = self.run_self_check()
            elif step == "sensors":
                answers = {str(n): first_byte(self._query(cmd)) for n, cmd in DLE_EOT.items()}
                result["sensors"] = answers
                self._set_paper_sensor(paper_sensor_state(answers.get("4")))
                self._refresh_warning(self.printer_status != OFFLINE)
            else:
                if step == "slip":
                    data = to_escpos(
                        build_check_slip(self.cfg.name or self.cfg.device_label, self.cfg.feed_before_cut),
                        cut="full", feed_before_cut=self.cfg.feed_before_cut,
                    )
                elif step == "beep":  # 1.2.7 buzzer test: ESC B 3 2, no paper
                    data = ESC_BEEP + bytes([3, 2])
                else:  # drawer: pulse both drawer pins (2 and 5); no paper
                    data = escpos_drawer(0) + escpos_drawer(1)
                self._ensure_open()
                self.transport.write(data)
                self._set_printer(True, self.printer_name or self.cfg.device_label)
            result["ok"] = True
        except Exception as exc:
            if step in ("slip", "drawer"):
                self._drop_transport()
                if not self.unconfigured:
                    self._set_printer(False, str(exc))
            result["error"] = str(exc)[:300]
            self.log(f"  check {step} failed: {exc}")
        result["at"] = now_iso()
        self.last_check = result
        self.write_status()
        return True

    # --- log upload (1.2.6) ----------------------------------------------------

    def load_marker(self) -> None:
        """A restart marker the app left for this printer → upload the log with its reason."""
        if self.log_file is None:
            return
        path = marker_path(self.log_file)
        data = read_marker(path)
        if data is None:
            return
        self._marker = {"reason": data["reason"], "path": path}
        self._marker_tries = 0
        self.log(f"restart marker: {data['reason']} at {data.get('at') or '?'}")

    def log_text(self, reason: str) -> str:
        assert self.log_file is not None
        header = (
            f"MeelMate Print {AGENT_VERSION} · printer {self.cfg.printer_id} · agent {self.cfg.agent_id} · "
            f"{platform.node().split('.')[0][:64]} · {platform.system()} · reason {reason} · {now_iso()}"
        )
        return build_log_text(
            self.log_file, self.log_file.with_name(APP_LOG_NAME),
            secrets=[self.cfg.token], header=header,
        )

    def ship_logs(self) -> None:
        """Start one upload when one is due. Never raises, never waits for the network."""
        if self._upload_busy or not (self._marker or self._log_requested):
            return
        if self.clock() < self._next_upload_at:
            return
        if self.log_file is None:
            if self._log_requested:
                self.log("log upload asked, but this agent has no log file (run by hand?)")
            self._log_requested = False
            self._marker = None
            return
        # A restart marker first (its reason tells Superadmin about the freeze), then an ask.
        reason = self._marker["reason"] if self._marker else "requested"
        self._upload_busy = True
        self._next_upload_at = self.clock() + LOG_RETRY_SECONDS
        try:
            self.spawn(lambda: self._upload(reason))
        except Exception as exc:  # no thread: try again later
            self._upload_busy = False
            self.log(f"log upload not started: {exc}")

    def _upload(self, reason: str) -> None:
        try:
            try:
                text = self.log_text(reason)
                self.api.upload_log(
                    agent_id=self.cfg.agent_id, reason=reason, text=text, agent_version=AGENT_VERSION
                )
            except Exception as exc:
                self._upload_failed(reason, exc)
                return
            self.log(f"log uploaded ({reason}, {len(text.encode('utf-8')) // 1024} KB)")
            self.last_log_upload = {"at": now_iso(), "reason": reason, "ok": True}
            self._next_upload_at = self.clock()  # the next one (if any) may go now
            if reason == "requested":
                self._log_requested = False
                self._requested_done_at = self.clock()
            elif self._marker:
                remove_marker(self._marker["path"])
                self._marker = None
        except Exception:  # never let the upload thread take anything down
            pass
        finally:
            self._upload_busy = False

    def _upload_failed(self, reason: str, exc: Exception) -> None:
        self.log(f"log upload failed ({reason}): {str(exc)[:200]}")
        self.last_log_upload = {"at": now_iso(), "reason": reason, "ok": False}
        if reason != "requested" and self._marker:
            self._marker_tries += 1
            if self._marker_tries >= MARKER_TRIES:
                self.log(f"log upload given up after {MARKER_TRIES} tries ({reason})")
                remove_marker(self._marker["path"])
                self._marker = None

    # --- test page on request (0.10.x) -----------------------------------------

    def handle_test_request(self) -> bool:
        """Print a test page when the app asked for one (``<id>.test`` next to the status
        file). Returns True when it handled a request."""
        if not self.status_file:
            return False
        request = test_request_path(self.status_file)
        if not request.exists():
            return False
        try:
            request.unlink()
        except OSError:
            pass
        mode = getattr(self.transport, "mode", "") or self.cfg.transport
        label = TRANSPORT_TEST_LABELS.get(mode, "TEST OK")
        name = self.cfg.name or self.cfg.device_label
        self.log(f"test page ({name})")
        try:
            if self.unconfigured:
                raise RuntimeError(self.transport.reason)
            data = to_escpos(
                build_test_page(label, self.paper_mm, self.cols, name),
                cut=self.cfg.cut,
                feed_before_cut=self.cfg.feed_before_cut,
            )
            self._ensure_open()
            self.transport.write(data)
        except Exception as exc:
            self._drop_transport()
            if not self.unconfigured:
                self._set_printer(False, str(exc))
            self.last_test = {"at": now_iso(), "ok": False, "error": str(exc)[:300]}
            self.log(f"  test page failed: {exc}")
        else:
            self._set_printer(True, self.printer_name or self.cfg.device_label)
            self.last_test = {"at": now_iso(), "ok": True, "error": ""}
            self.log("  test page sent")
        self.write_status()
        return True

    # --- jobs ---------------------------------------------------------------

    def _device_label(self) -> str:
        mode = getattr(self.transport, "mode", "") or ""
        return {"usb": "foodchow-usb", "bluetooth": "foodchow-bt", "network": "foodchow-wifi"}.get(
            mode, self.cfg.device_label
        )

    def _ack(self, job_id: str, status: str, error: str = "", paper_used_mm: int = 0, route: str = "") -> None:
        extra: dict[str, Any] = {"paper_used_mm": int(paper_used_mm)} if paper_used_mm > 0 else {}
        if route:
            extra["route"] = route  # 1.2.7: "main" | "backup"
        try:
            self.api.ack(job_id, status=status, error_message=error, device_label=self._device_label(), **extra)
        except PrintApiError as exc:
            self.log(f"  ack {status} failed: {exc}")

    def process(self, job: dict) -> bool:
        job_id = str(job["id"])
        label = job_label(job)
        kind = str(job.get("kind") or "").lower()
        self.log(f"job {job_id} {label}")
        main_down = ""
        if self.printer_status == OFFLINE and not self.unconfigured:
            # 1.2.4: the last check said offline → fail now instead of a long connect attempt
            # (a Mac Bluetooth one took 24 s). The next check (every 2 s) brings it back.
            # 1.2.7: unless a WiFi backup route is on: then the slip goes there.
            main_down = offline_job_error(self.printer_error)
            if self.backup_transport() is None:
                return self._finish(job, label, False, main_down)
        self._ack(job_id, "printing")
        logo = None
        if kind == "bill":  # 1.2.7 shop logo; not cached yet / any problem → no logo
            logo = self.logos.raster((job.get("payload") or {}).get("logo"), self.paper_mm)
        try:
            data = render_job(
                job, cols=self.cols, qr=self.cfg.print_qr, kot_layout=self.cfg.kot_layout,
                cut=self.cfg.cut, feed_before_cut=self.cfg.feed_before_cut,
                logo=logo, buzzer=self.kot_buzzer,
            )
        except Exception as exc:  # a payload we cannot render is not a printer problem
            return self._finish(job, label, False, f"Render failed: {exc}")
        try:
            route, n = self._send(data, main_down=main_down)
        except Exception as exc:
            return self._finish(job, label, False, str(exc))
        self.log(f"  wrote {n} bytes via {route}")
        if route == "main":
            self._set_printer(True, self.printer_name or self.cfg.device_label)
        mm = job_paper_mm(job, cols=self.cols, qr=self.cfg.print_qr, kot_layout=self.cfg.kot_layout,
                          feed_before_cut=self.cfg.feed_before_cut, logo=logo)
        done = self._finish(job, label, True, "", paper_used_mm=mm, route=route)
        if kind == "bill":
            self.save_last_bill(job)
        if route == "main" and self._sensor_answered:  # after the ack: never delays or fails the job
            self.read_paper_sensor()
            self._refresh_warning(True)
        return done

    def _finish(self, job: dict, label: str, ok: bool, error: str, paper_used_mm: int = 0,
                route: str = "") -> bool:
        error = error[:500]
        self._ack(str(job["id"]), "printed" if ok else "failed", error, paper_used_mm if ok else 0,
                  route if ok else "")
        self.log("  ack printed" if ok else f"  FAIL: {error}")
        self.last_job = {
            "id": str(job["id"]),
            "kind": job.get("kind") or "",
            "label": label,
            "status": "printed" if ok else "failed",
            "at": now_iso(),
            "error": error,
        }
        return ok

    # --- loop ---------------------------------------------------------------

    def write_status(self) -> None:
        if not self.status_file:
            return
        try:
            write_json_atomic(self.status_file, self.status())
        except OSError as exc:
            self.log(f"status file: {exc}")

    def status(self) -> dict[str, Any]:
        return {
            "version": AGENT_VERSION,
            "pid": os.getpid(),
            "updated_at": now_iso(),
            "state": self.state,
            "error": self.error,
            "agent_id": self.cfg.agent_id,
            "printer_id": self.cfg.printer_id,
            "name": self.cfg.name or self.cfg.device_label,
            "transport": self.cfg.transport,
            "api_ok": self.api_ok,
            "api_error": self.api_error,
            "shop": self.shop,
            "printer_status": self.printer_status,
            "printer_name": self.printer_name,
            "printer_error": self.printer_error,
            "printer_warning": self.printer_warning,
            # 1.2.6: DLE EOT 4 reading, the server's PaperState, the printer check.
            "paper_sensor": self.paper_sensor,
            "paper": self.paper,
            "capabilities": self.capabilities,
            "check": self.last_check,
            # 1.2.7 extras
            "backup_route": self.backup_route,
            "route_ok": {"main": self.printer_status == ONLINE, "backup": self.backup_ok},
            "self_check": self.self_check,
            "kot_buzzer": self.kot_buzzer,
            "reprint_last_enabled": self.reprint_last_enabled,
            "last_bill": {"job_id": str((self.last_bill.get("job") or {}).get("id") or ""),
                          "label": self.last_bill.get("label") or "", "at": self.last_bill.get("at")}
            if self.last_bill else None,
            "last_reprint": self.last_reprint,
            "setup": self.setup,
            "printer_checked_at": self.printer_checked_at,
            "last_job": self.last_job,
            # 0.8.0: the paper jobs print on now (test page / preview read it back).
            "paper_mm": self.paper_mm,
            "cols": self.cols,
            "paper_from": self.paper_from,
            # 0.10.x: what Superadmin set it to print (read-only in the app), last test page.
            "prints": self.prints,
            "routing": self.routing,
            "last_test": self.last_test,
        }

    def start(self) -> None:
        self.log(
            f"MeelMate print agent v{AGENT_VERSION} · printer={self.cfg.printer_id} "
            f"agent_id={self.cfg.agent_id} "
            f"transport={self.cfg.transport} paper={self.paper_mm}mm/{self.cols}col "
            f"poll={self.cfg.poll_seconds}s heartbeat={self.cfg.heartbeat_seconds}s "
            f"check={self.cfg.printer_check_seconds}s "
            f"stations={','.join(self.cfg.stations) or 'all'} drawer={'on' if self.cfg.cash_drawer else 'off'}"
        )
        self.load_marker()
        self.load_last_bill()
        self.check_printer()
        self.heartbeat()
        self.ship_logs()
        self.state = "running"
        self.write_status()

    def tick(self) -> int:
        """One loop pass; returns how many jobs it handled."""
        check_every = self.cfg.printer_check_seconds
        if check_every and self.printer_status == OFFLINE:
            check_every = min(check_every, OFFLINE_CHECK_SECONDS)
        if check_every and self.clock() - self._last_check >= check_every:
            self.check_printer()
        if self._hb_due or self.clock() - self._last_hb >= self.cfg.heartbeat_seconds:
            self.heartbeat()
        self.ship_logs()
        if self.self_check_due():
            self.run_self_check()
        elif self.backup_route:
            self.check_backup()
        self.handle_test_request()
        self.handle_check_request()
        self.handle_reprint_request()
        try:
            jobs = [] if self.unconfigured else self.api.list_pending(limit=10)
        except PrintApiError as exc:
            if self.api_ok or self.api_error != str(exc):
                self.log(f"poll error: {exc}")
            self.api_ok, self.api_error = False, str(exc)
            jobs = []
        for job in jobs:
            self.process(job)
            self.write_status()
        if self._hb_due:
            self.heartbeat()
        self.write_status()
        return len(jobs)

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> None:
        self.start()
        try:
            while not should_stop():
                handled = self.tick()
                self.sleep(0.3 if handled else self.cfg.poll_seconds)
        finally:
            self.state = "stopped"
            self.write_status()
            self._drop_transport()
