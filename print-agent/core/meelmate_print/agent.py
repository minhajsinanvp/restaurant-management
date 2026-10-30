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
  § Paper from superadmin).

Platform-neutral: the Windows build uses this too.
"""
from __future__ import annotations

import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from meelmate_print.api import PrintApi, PrintApiError
from meelmate_print.config import AGENT_VERSION, AgentConfig, effective_paper, server_paper
from meelmate_print.render import build_test_page, render_job, to_escpos

ONLINE, OFFLINE, UNKNOWN = "online", "offline", "unknown"
# While the printer is offline, check it this often (1.2.2: 3 s, 1.2.4: 2 s) instead of every
# ``printer_check_seconds``: a printer switched back on shows online within ~2 s.
OFFLINE_CHECK_SECONDS = 2.0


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
    ):
        self.cfg = cfg
        self.transport = transport
        self.api = api or PrintApi(cfg)
        self.status_file = Path(status_file) if status_file else None
        self.app = app
        self.clock = clock
        self.sleep = sleep
        self.log = log

        self.transport_open = False
        self.printer_status = UNKNOWN
        self.printer_error = ""
        self.printer_name = ""
        self.printer_checked_at: str | None = None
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
        self._set_printer(ok, detail)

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

    def _ack(self, job_id: str, status: str, error: str = "") -> None:
        try:
            self.api.ack(job_id, status=status, error_message=error, device_label=self._device_label())
        except PrintApiError as exc:
            self.log(f"  ack {status} failed: {exc}")

    def process(self, job: dict) -> bool:
        job_id = str(job["id"])
        label = job_label(job)
        self.log(f"job {job_id} {label}")
        if self.printer_status == OFFLINE and not self.unconfigured:
            # 1.2.4: the last check said offline → fail now instead of a long connect attempt
            # (a Mac Bluetooth one took 24 s). The next check (every 2 s) brings it back.
            return self._finish(job, label, False, offline_job_error(self.printer_error))
        self._ack(job_id, "printing")
        try:
            data = render_job(
                job, cols=self.cols, qr=self.cfg.print_qr, kot_layout=self.cfg.kot_layout,
                cut=self.cfg.cut, feed_before_cut=self.cfg.feed_before_cut,
            )
        except Exception as exc:  # a payload we cannot render is not a printer problem
            return self._finish(job, label, False, f"Render failed: {exc}")
        try:
            self._ensure_open()
            n = self.transport.write(data)
        except Exception as exc:
            self._drop_transport()
            self._set_printer(False, str(exc))
            return self._finish(job, label, False, str(exc))
        self.log(f"  wrote {n} bytes via {getattr(self.transport, 'mode', '') or self.cfg.transport}")
        self._set_printer(True, self.printer_name or self.cfg.device_label)
        return self._finish(job, label, True, "")

    def _finish(self, job: dict, label: str, ok: bool, error: str) -> bool:
        error = error[:500]
        self._ack(str(job["id"]), "printed" if ok else "failed", error)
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
        self.check_printer()
        self.heartbeat()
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
        self.handle_test_request()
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
