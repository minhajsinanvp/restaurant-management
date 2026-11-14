"""What the Printers window can do (0.10.x), shared by the Mac app (WKWebView) and the Windows
app (pywebview). The window's JavaScript calls ``PrintersApi.call(method, params)`` and gets
``{"ok": true, "data": …}`` or ``{"ok": false, "error": "…"}``. No AppKit / Win32 here;
``tests/test_app_api.py`` covers it. See print-agent.md § Printers window.

What a printer prints is **read-only** here: Superadmin sets it, the agent hears it with each
heartbeat (``prints``) and writes it to its status file.
"""
from __future__ import annotations

import json
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from meelmate_print.agent import capabilities_path, check_request_path, reprint_request_path, test_request_path
from meelmate_print.app_support import (
    APP_NAME,
    DEFAULT_API_BASE,
    ConnectError,
    check_connection,
    clean_agent_id,
    default_agent_id,
    has_token,
    new_roll,
    parse_host_port,
    set_connection,
)
from meelmate_print.config import (
    AGENT_VERSION,
    ConfigError,
    add_printer,
    base_agent_id,
    has_printers_list,
    printer_agent_id,
    printer_entries,
    printer_key,
    printer_name,
    read_raw,
    remove_printer,
    update_printer,
    with_printers_list,
    write_raw,
)
from meelmate_print.discovery import network_choice
from meelmate_print.printer_check import assemble_capabilities, connection_of, paper_text

PRINTS_EVERYTHING = "Everything (not set up yet)"
SETTING_KEYS = ("paper", "print_qr", "cut", "feed_before_cut")
CHOICE_KEYS = ("transport", "usb", "bluetooth", "network", "cups", "windows")


class ApiError(RuntimeError):
    """A message for the person at the window (shown as is)."""


def connection_label(entry: dict) -> str:
    transport = str(entry.get("transport") or "").lower()
    if transport == "usb":
        usb = entry.get("usb") or {}
        try:
            return f"USB · {int(usb.get('vendor_id', 0x0456)):04x}:{int(usb.get('product_id', 0x0808)):04x}"
        except (TypeError, ValueError):
            return "USB"
    if transport in ("bluetooth", "bt", "serial"):
        bt = entry.get("bluetooth") or {}
        return f"Bluetooth · {bt.get('address') or bt.get('port') or '?'}"
    if transport in ("network", "wifi"):
        net = entry.get("network") or {}
        return f"WiFi / Ethernet · {net.get('host') or '?'}:{net.get('port') or 9100}"
    if transport == "cups":
        return f"Mac printer · {(entry.get('cups') or {}).get('queue') or '?'}"
    if transport == "windows":
        return f"Windows printer · {(entry.get('windows') or {}).get('printer') or '?'}"
    if transport == "dry-run":
        return "Test mode (prints nothing)"
    return "No connection chosen"


def _local_time(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return when.strftime("%I:%M %p").lstrip("0")


def card_status(
    entry: dict,
    status: dict | None,
    *,
    connected: bool,
    running: bool,
    restart_in: float | None = None,
    agent_error: str = "",
) -> dict[str, str]:
    """``{tone, label, detail}`` for one printer card. Tones: online (green), offline (amber),
    error (red), idle (grey), paused (grey)."""
    if entry.get("enabled", True) is False:
        return {"tone": "paused", "label": "Paused", "detail": "Not printing until you resume it."}
    if not connected:
        return {"tone": "error", "label": "Not connected to MeelMate", "detail": ""}
    if not running:
        wait = f" Restarting in {int(restart_in)} s." if restart_in else ""
        return {"tone": "error", "label": "Stopped", "detail": (agent_error + wait).strip()}
    st = status or {}
    if not st or st.get("state") == "starting":
        return {"tone": "idle", "label": "Starting…", "detail": ""}
    if not st.get("api_ok"):
        return {"tone": "error", "label": "Can't reach MeelMate", "detail": str(st.get("api_error") or "")}
    pstatus = st.get("printer_status") or "unknown"
    perr = str(st.get("printer_error") or "")
    if pstatus == "online":
        return {"tone": "online", "label": "Online", "detail": ""}
    if pstatus == "offline":
        return {"tone": "offline", "label": "Printer is off or not reachable", "detail": perr}
    if "No printer chosen" in perr:
        return {"tone": "offline", "label": "No connection chosen", "detail": "Use Replace to pick the printer."}
    return {"tone": "idle", "label": "Checking printer…", "detail": perr}


class PrintersApi:
    """``fleet`` is the app's ``Fleet`` (read-only use: status files, running state).
    ``run_helper(*args) -> (exit code, output)`` runs the app binary as a one-shot child.
    ``on_change()`` is called after config.yaml changed; the app re-syncs its printers on
    its main thread. ``open_log()`` shows the log folder."""

    def __init__(
        self,
        config_path: Path,
        *,
        fleet: Any,
        run_helper: Callable[..., tuple[int, str]],
        on_change: Callable[[], None] = lambda: None,
        on_connected: Callable[[], None] = lambda: None,
        open_log: Callable[[], None] = lambda: None,
        check: Callable[..., dict] = check_connection,
        roll: Callable[..., dict] = new_roll,
        platform: str = "mac",
        version: str = AGENT_VERSION,
        work_dir: Path | None = None,
    ):
        self.config_path = Path(config_path)
        self.fleet = fleet
        self.run_helper = run_helper
        self.on_change = on_change
        self.on_connected = on_connected
        self.open_log_cb = open_log
        self.check = check
        self.roll = roll
        self.platform = platform
        self.version = version
        self.work_dir = Path(work_dir) if work_dir else self.config_path.parent

    # --- dispatch ---------------------------------------------------------------------------

    METHODS = (
        "state", "connect", "discover", "test_new", "add", "rename", "settings", "pause",
        "resume", "remove", "replace", "test_page", "open_log", "parse_address", "hello",
        # 1.2.6: paper low + printer check
        "new_roll", "check_step", "check_status", "check_connections", "save_check",
        # 1.2.7 extras
        "reprint_last",
    )

    def call(self, method: str, params: dict | None = None) -> dict[str, Any]:
        if method not in self.METHODS:
            return {"ok": False, "error": f"Unknown action {method!r}"}
        try:
            data = getattr(self, method)(**(params or {}))
        except (ApiError, ConfigError, ConnectError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        except TypeError as exc:
            return {"ok": False, "error": f"Bad request: {exc}"}
        return {"ok": True, "data": data}

    # --- config -----------------------------------------------------------------------------

    def _raw(self) -> dict:
        return read_raw(self.config_path)

    def _save(self, raw: dict) -> None:
        write_raw(self.config_path, raw)
        self.on_change()

    def _entry(self, raw: dict, printer_id: str) -> dict:
        for entry in printer_entries(raw):
            if entry["id"] == printer_id:
                return entry
        raise ApiError("That printer is no longer in the list.")

    def _status(self, printer_id: str) -> dict | None:
        try:
            data = json.loads(self.fleet.status_file(printer_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if data.get("pid") != self.fleet.pid(printer_id):
            return None  # left over from an agent that has stopped
        return data

    # --- read -------------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        raw = self._raw()
        connected = has_token(raw)
        entries = printer_entries(raw) if has_printers_list(raw) else []
        cards = []
        shop: dict | None = None
        api_ok = False
        api_errors: list[str] = []
        for entry in entries:
            pid = entry["id"]
            status = self._status(pid)
            sup = self.fleet.supervisors.get(pid)
            running = bool(sup and sup.running)
            if status and isinstance(status.get("shop"), dict) and status["shop"].get("name"):
                shop = status["shop"]
            if status and status.get("api_ok"):
                api_ok = True
            elif status and status.get("api_error"):
                api_errors.append(str(status["api_error"]))
            prints = status.get("prints") if status else None
            last_job = (status or {}).get("last_job") or None
            last_test = (status or {}).get("last_test") or None
            cards.append({
                "id": pid,
                "name": printer_name(entry),
                "agent_id": printer_agent_id(raw, entry),
                "enabled": entry.get("enabled", True) is not False,
                "transport": str(entry.get("transport") or "none"),
                "connection": connection_label(entry),
                "key": printer_key(entry),
                "status": card_status(
                    entry, status, connected=connected, running=running,
                    restart_in=sup.restart_in() if sup else None,
                    agent_error=sup.last_error if sup else "",
                ),
                "prints": prints if isinstance(prints, list) else None,
                "routing": (status or {}).get("routing") or "",
                "paper": {
                    "mm": (status or {}).get("paper_mm") or (80 if str(entry.get("paper")) == "80" else 58),
                    "from": (status or {}).get("paper_from") or "config",
                    "config_mm": 80 if str(entry.get("paper")) == "80" else 58,
                },
                # 1.2.6: the server's PaperState → words, the sensor, the printer check.
                "paper_alert": dict(zip(("level", "text"), paper_text((status or {}).get("paper")))),
                "paper_sensor": (status or {}).get("paper_sensor") or "",
                "capabilities": self._capabilities(pid),
                # 1.2.7 extras (from the agent's status file)
                "backup_route": (status or {}).get("backup_route"),
                "route_ok": (status or {}).get("route_ok"),
                "self_check": (status or {}).get("self_check"),
                "kot_buzzer": bool((status or {}).get("kot_buzzer")),
                "last_bill": (status or {}).get("last_bill"),
                "last_reprint": (status or {}).get("last_reprint"),
                "can_reprint": bool(status and status.get("reprint_last_enabled", True) is not False
                                    and status.get("last_bill") and running),
                "reprint_hidden": bool(status and status.get("reprint_last_enabled") is False),
                "setup": (status or {}).get("setup"),
                "print_qr": entry.get("print_qr", True) is not False,
                "cut": str(entry.get("cut") or "full"),
                "feed_before_cut": int(entry.get("feed_before_cut") or 0),
                "last_job": {
                    **last_job, "time": _local_time(last_job.get("at")),
                } if isinstance(last_job, dict) else None,
                "last_test": {
                    **last_test, "time": _local_time(last_test.get("at")),
                } if isinstance(last_test, dict) else None,
            })
        warnings = []
        everything = [c["name"] for c in cards if c["enabled"] and c["routing"] == "all"]
        if len(everything) >= 2:
            warnings.append({
                "kind": "catch_all",
                "text": (
                    f"{' and '.join(everything[:3])} all print everything, so each ticket goes to "
                    "whichever printer asks first. Ask MeelMate to set what each printer prints."
                ),
            })
        return {
            "app": {"name": APP_NAME, "version": self.version, "platform": self.platform},
            "connected": connected,
            "server": str(raw.get("api_base") or DEFAULT_API_BASE),
            "computer_id": base_agent_id(raw) if connected else default_agent_id(),
            "shop": shop,
            # Every running printer fails to reach the server: say it once, at the top.
            "api_error": api_errors[0] if api_errors and not api_ok else "",
            "printers": cards,
            "warnings": warnings,
        }

    # --- connect ----------------------------------------------------------------------------

    def connect(self, server: str = "", token: str = "", name: str = "") -> dict:
        raw = self._raw()
        server = (server or "").strip() or str(raw.get("api_base") or DEFAULT_API_BASE)
        token = (token or "").strip() or str(raw.get("token") or "")
        if not token or token.startswith("REPLACE"):
            raise ApiError("Paste the shop print token from MeelMate Superadmin → Printer.")
        agent_id = clean_agent_id(name) or str(raw.get("agent_id") or "") or default_agent_id()
        shop = self.check(server, token, agent_id, version=self.version, app=self.platform)
        out = with_printers_list(set_connection(raw, api_base=server, token=token, agent_id=agent_id))
        self._save(out)
        self.on_connected()  # the app turns on "start at login" here, once
        return {"shop": shop}

    # --- find + add -------------------------------------------------------------------------

    def discover(self, kind: str) -> list[dict]:
        code, out = self.run_helper("--discover", kind)
        lines = [ln for ln in out.splitlines() if ln.strip().startswith("[")]
        if code != 0 or not lines:
            reason = out.strip().splitlines()[-1] if out.strip() else f"exit {code}"
            if kind == "bluetooth" and ("134" in reason or "permission" in reason.lower()):
                reason = "Allow Bluetooth for MeelMate Print in System Settings → Privacy & Security."
            raise ApiError(reason)
        found = json.loads(lines[-1])
        raw = self._raw()
        added = {printer_key(e): printer_name(e) for e in printer_entries(raw)} if has_printers_list(raw) else {}
        for item in found:
            item["added_as"] = added.get(item.get("key"), "")
        return found

    def parse_address(self, text: str) -> dict:
        """"192.168.1.50" / "192.168.1.50:9100" → a network choice (the Type IP box)."""
        host, port = parse_host_port(text)
        return network_choice(host, port)

    def _clean_choice(self, choice: dict) -> dict:
        if not isinstance(choice, dict) or str(choice.get("transport") or "") not in (
            "usb", "bluetooth", "network", "cups", "windows", "dry-run",
        ):
            raise ApiError("Pick a printer first.")
        return {k: choice[k] for k in CHOICE_KEYS if k in choice}

    def test_new(self, choice: dict, paper: int = 58) -> dict:
        """Test page on a printer that isn't added yet (no agent holds it)."""
        entry = {"id": "test", "name": "New printer", **self._clean_choice(choice),
                 "paper": 80 if int(paper or 58) == 80 else 58}
        self.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", suffix=".yaml", prefix="test-", dir=self.work_dir, delete=False, encoding="utf-8"
        ) as fh:
            path = Path(fh.name)
        try:
            write_raw(path, {"printers": [entry]})
            code, out = self.run_helper("--test-page", "--config", str(path), "--printer", "test")
        finally:
            path.unlink(missing_ok=True)
        if code != 0:
            raise ApiError(out.strip().splitlines()[-1] if out.strip() else "The printer did not answer.")
        return {"sent": True}

    def add(self, choice: dict, name: str, paper: int = 58) -> dict:
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError("Give the printer a name, e.g. Kitchen printer.")
        raw = self._raw()
        if not has_token(raw):
            raise ApiError("Connect to MeelMate first.")
        entry = {**self._clean_choice(choice), "name": name, "cash_drawer": True,
                 "paper": 80 if int(paper or 58) == 80 else 58}
        out, stored = add_printer(raw, entry)
        self._save(out)
        return {"id": stored["id"], "agent_id": stored["agent_id"]}

    # --- one printer ------------------------------------------------------------------------

    def rename(self, id: str, name: str) -> dict:
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError("The name can't be empty.")
        raw = self._raw()
        self._entry(raw, id)
        self._save(update_printer(raw, id, {"name": name, "device_label": None}))
        return {"id": id}

    def settings(self, id: str, **changes: Any) -> dict:
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key not in SETTING_KEYS:
                raise ApiError(f"{key} can't be changed here.")
            if key == "paper":
                clean["paper"] = 80 if int(value) == 80 else 58
            elif key == "print_qr":
                clean["print_qr"] = bool(value)
            elif key == "cut":
                if value not in ("full", "partial", "none"):
                    raise ApiError("Cutter is full, partial or none.")
                clean["cut"] = value
            elif key == "feed_before_cut":
                clean["feed_before_cut"] = max(0, min(int(value), 8))
        raw = self._raw()
        self._entry(raw, id)
        self._save(update_printer(raw, id, clean))
        return {"id": id}

    def pause(self, id: str) -> dict:
        raw = self._raw()
        self._entry(raw, id)
        self._save(update_printer(raw, id, {"enabled": False}))
        return {"id": id}

    def resume(self, id: str) -> dict:
        raw = self._raw()
        self._entry(raw, id)
        self._save(update_printer(raw, id, {"enabled": None}))
        return {"id": id}

    def remove(self, id: str) -> dict:
        raw = self._raw()
        self._entry(raw, id)
        self._save(remove_printer(raw, id))
        return {"id": id}

    def replace(self, id: str, choice: dict) -> dict:
        """A new physical printer in the same place: same id and agent_id, so Superadmin
        keeps what it set this printer to print."""
        raw = self._raw()
        entry = self._entry(raw, id)
        changes: dict[str, Any] = dict(self._clean_choice(choice))
        for key in CHOICE_KEYS:  # drop the old connection's block
            if key not in changes and key in entry:
                changes[key] = None
        self._save(update_printer(raw, id, changes))
        return {"id": id}

    def test_page(self, id: str) -> dict:
        raw = self._raw()
        entry = self._entry(raw, id)
        sup = self.fleet.supervisors.get(id)
        if sup is not None and sup.running:
            # The running agent holds the USB / Bluetooth link: ask it (next loop, ~2 s).
            request = test_request_path(self.fleet.status_file(id))
            request.parent.mkdir(parents=True, exist_ok=True)
            request.write_text(datetime.now().isoformat(), encoding="utf-8")
            return {"queued": True}
        if entry.get("enabled", True) is False or not has_token(raw):
            code, out = self.run_helper("--test-page", "--config", str(self.config_path), "--printer", id)
            if code != 0:
                raise ApiError(out.strip().splitlines()[-1] if out.strip() else "The printer did not answer.")
            return {"sent": True}
        raise ApiError("The printer is starting. Try again in a few seconds.")

    def open_log(self) -> dict:
        self.open_log_cb()
        return {}

    # --- paper low + printer check (1.2.6) -----------------------------------------------------

    def new_roll(self, id: str) -> dict:
        """"New roll fitted": the server resets this printer's paper counter."""
        raw = self._raw()
        entry = self._entry(raw, id)
        if not has_token(raw):
            raise ApiError("Connect to MeelMate first.")
        row = self.roll(
            str(raw.get("api_base") or DEFAULT_API_BASE), str(raw.get("token") or ""),
            printer_agent_id(raw, entry),
        )
        return {"id": id, "paper": row.get("paper") if isinstance(row, dict) else None}

    def reprint_last(self, id: str) -> dict:
        """1.2.7 "Reprint last bill": ask the running agent (between jobs, like the test page)."""
        raw = self._raw()
        self._entry(raw, id)
        status = self._status(id) or {}
        if status.get("reprint_last_enabled") is False:
            raise ApiError("Reprint last bill is switched off for this printer.")
        if not status.get("last_bill"):
            raise ApiError("No bill printed on this printer yet.")
        sup = self.fleet.supervisors.get(id)
        if sup is None or not sup.running:
            raise ApiError("The printer is starting. Try again in a few seconds.")
        request = reprint_request_path(self.fleet.status_file(id))
        request.parent.mkdir(parents=True, exist_ok=True)
        request.write_text(datetime.now().isoformat(), encoding="utf-8")
        return {"queued": True, "before": (status.get("last_reprint") or {}).get("at")}

    def _capabilities(self, printer_id: str) -> dict | None:
        try:
            data = json.loads(capabilities_path(self.fleet.status_file(printer_id)).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def check_step(self, id: str, step: str) -> dict:
        """Ask the running agent to run one check step (sensors | slip | drawer) between jobs,
        like the test page: it holds the USB / Bluetooth link and never prints two at once."""
        if step not in ("sensors", "slip", "drawer", "beep", "selfcheck"):
            raise ApiError("Unknown check step.")
        raw = self._raw()
        entry = self._entry(raw, id)
        sup = self.fleet.supervisors.get(id)
        if entry.get("enabled", True) is False:
            raise ApiError("Resume the printer first, then check it.")
        if sup is None or not sup.running:
            raise ApiError("The printer is starting. Try again in a few seconds.")
        nonce = uuid.uuid4().hex[:12]
        request = check_request_path(self.fleet.status_file(id))
        request.parent.mkdir(parents=True, exist_ok=True)
        tmp = request.with_name(request.name + ".tmp")
        tmp.write_text(json.dumps({"step": step, "nonce": nonce}), encoding="utf-8")
        tmp.replace(request)
        return {"queued": True, "nonce": nonce}

    def check_status(self, id: str, nonce: str) -> dict:
        """The step's result once the agent wrote it to its status file, else pending."""
        check = (self._status(id) or {}).get("check")
        if isinstance(check, dict) and check.get("nonce") == nonce:
            return {"pending": False, **check}
        return {"pending": True}

    def check_connections(self, id: str) -> dict:
        """Step 4: this printer's own connection + every other printer this computer can see
        (USB + WiFi / Ethernet search) for the person to tick the ones that are the same
        printer. A backup route comes in 1.2.7."""
        raw = self._raw()
        entry = self._entry(raw, id)
        current = connection_of(entry)
        others: list[dict] = []
        errors: list[str] = []
        for kind in ("usb", "network"):
            try:
                found = self.discover(kind)
            except (ApiError, ValueError) as exc:
                errors.append(f"{kind}: {exc}")
                continue
            for item in found:
                conn = connection_of(item.get("choice") or {})
                if not conn or conn == current:
                    continue
                others.append({**conn, "label": str(item.get("label") or conn["label"])[:80],
                               "detail": str(item.get("detail") or "")[:120]})
        return {"current": current, "found": others, "errors": errors}

    def save_check(self, id: str, sensors: dict | None = None, answers: dict | None = None,
                   connections: list | None = None) -> dict:
        """Save what the check found (``<id>.capabilities.json``; the agent sends it in the
        next heartbeat, no restart). A ruler / cutter answer that differs from the printer's
        settings also updates them (that restarts the printer)."""
        raw = self._raw()
        entry = self._entry(raw, id)
        conns = [c for c in (connections or []) if isinstance(c, dict)]
        current = connection_of(entry)
        if current and current not in conns:
            conns.insert(0, current)
        caps = assemble_capabilities(sensors, answers, conns, previous=self._capabilities(id))
        path = capabilities_path(self.fleet.status_file(id))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(caps, indent=1), encoding="utf-8")
        tmp.replace(path)
        changes: dict[str, Any] = {}
        status = self._status(id) or {}
        if caps["paper_mm"] and status.get("paper_from") != "superadmin":
            if caps["paper_mm"] != (80 if str(entry.get("paper")) == "80" else 58):
                changes["paper"] = caps["paper_mm"]
        if caps["cutter"] == "no" and (answers or {}).get("cut") == "no_cutter" and entry.get("cut") != "none":
            changes["cut"] = "none"
        if changes:
            self._save(update_printer(raw, id, changes))
        return {"capabilities": caps, "changed": sorted(changes)}

    def hello(self, drawn: int = 0) -> dict:
        """The page says it has drawn (the app logs it: proof the window works)."""
        return {"drawn": int(drawn)}


def _short(text: str, n: int = 60) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def prints_text(card: dict) -> str:
    if not card.get("enabled", True):
        return "Paused"
    prints = card.get("prints")
    if prints is None:
        return "waiting for MeelMate"
    if not prints:
        return "prints nothing yet"
    return ", ".join(prints)


def menu_summary(state: dict) -> dict[str, Any]:
    """The menu bar / tray view of ``PrintersApi.state()``: icon tone, connection line, one
    line per printer and the first warning. Tones: online · offline · error · idle."""
    printers = []
    tones = []
    for card in state.get("printers") or []:
        status = card.get("status") or {}
        tone = status.get("tone") or "idle"
        if card.get("enabled", True):
            tones.append(tone)
        last = ""
        job = card.get("last_job")
        if job:
            last = f"Last: {job.get('label')} {'printed' if job.get('status') == 'printed' else 'not printed'} {job.get('time') or ''}".rstrip()
        alert = card.get("paper_alert") or {}
        paper = str(alert.get("text") or "") if card.get("enabled", True) else ""
        sc0 = card.get("self_check") or {}
        if (paper or (card.get("enabled", True) and sc0.get("ok") is False)) and tone == "online":
            tone = "offline"  # 1.2.6: paper low / out → amber (1.2.7: or a failed self-check)
            if card.get("enabled", True):
                tones[-1] = tone
        sc = card.get("self_check") if card.get("enabled", True) else None
        problems = list(sc.get("problems") or []) if isinstance(sc, dict) and sc.get("ok") is False else []
        printers.append({
            "id": card["id"],
            "enabled": card.get("enabled", True),
            "paper": paper,
            # 1.2.7: tray "Reprint last bill" + last morning self-check problems
            "can_reprint": bool(card.get("can_reprint")),
            "self_check": (f"Printer check: {len(problems)} problem{'' if len(problems) == 1 else 's'} · "
                           + ", ".join(problems)) if problems else "",
            "self_check_at": (sc or {}).get("at") if problems else None,
            "tone": "paused" if not card.get("enabled", True) else tone,
            "title": f"{card['name']} — {prints_text(card)}",
            "status": f"{status.get('label') or ''} · {card.get('connection') or ''}",
            "detail": _short(status.get("detail") or ""),
            "last": last,
        })
    if not state.get("connected"):
        tone, connection = "error", "Not connected — open Printers… to connect"
    elif state.get("api_error"):
        tone, connection = "error", f"Can't reach MeelMate — {_short(state['api_error'], 48)}"
    else:
        shop = (state.get("shop") or {}).get("name") or ""
        connection = f"Connected · {shop}" if shop else "Connected to MeelMate"
        if not printers:
            tone = "offline"
        else:
            tone = next((t for t in ("error", "offline", "idle", "online") if t in tones), "idle")
    warnings = state.get("warnings") or []
    warning = ""
    if warnings and warnings[0].get("kind") == "catch_all":
        warning = "Several printers print everything — ask MeelMate to set them"
    elif warnings:
        warning = _short(warnings[0].get("text") or "")
    paper_lines = [f"{p['title'].split(' — ')[0]}: {p['paper']}" for p in printers if p.get("paper")]
    names = "; ".join(f"{p['title']} ({p['status'].split(' · ')[0]})" for p in printers)
    return {
        "tone": tone,
        "connection": connection,
        "printers": printers,
        "warning": warning,
        "paper_warning": paper_lines[0] if paper_lines else "",
        "self_check_warning": next((f"{p['title'].split(' — ')[0]}: {p['self_check']}" for p in printers if p.get("self_check")), ""),
        "tooltip": f"{APP_NAME}: {connection}" + (f" — {names}" if names else ""),
    }
