"""Mac app logic without AppKit (agent 0.6.0) — paths, config edits, menu text, agent
supervisor, login item. ``mac_app.py`` is the AppKit glue on top; tests cover this file.
See print-agent.md § Mac app.
"""
from __future__ import annotations

import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

APP_NAME = "MeelMate Print"
LABEL = "com.meelmate.print"
DEFAULT_API_BASE = "https://api.meelmate.in/api/v1"  # :8000 (old example) is closed
BACKOFF_SECONDS = (2, 5, 10, 30)
HEALTHY_RUN_SECONDS = 60  # a child that ran this long resets the backoff
STALE_STATUS_SECONDS = 90  # status.json not rewritten for this long = hung agent
LOG_MAX_BYTES = 5 * 1024 * 1024


# --- paths ---------------------------------------------------------------------


def test_home() -> Path | None:
    """``MEELMATE_PRINT_HOME`` keeps a dev/test run away from the real install
    (own config/status/log, and never touches ~/Library/LaunchAgents)."""
    raw = os.environ.get("MEELMATE_PRINT_HOME", "").strip()
    return Path(raw).expanduser() if raw else None


def support_dir() -> Path:
    return test_home() or Path.home() / "Library" / "Application Support" / APP_NAME


def config_path() -> Path:
    return support_dir() / "config.yaml"


def status_path() -> Path:
    return support_dir() / "status.json"


def lock_path() -> Path:
    return support_dir() / "app.lock"


def log_path() -> Path:
    home = test_home()
    return (home / "print-agent.log") if home else Path.home() / "Library" / "Logs" / "MeelMate" / "print-agent.log"


def launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_path(executable: str | None = None) -> Path | None:
    """``…/MeelMate Print.app`` when running from the built app, else None."""
    exe = Path(executable or sys.executable).resolve()
    if exe.parent.name == "MacOS" and exe.parent.parent.name == "Contents":
        return exe.parent.parent.parent
    return None


def install_problem(bundle: Path | None) -> str:
    """Why the app must be moved before it can run from here ("" = fine). A login item
    pointing into a DMG or a translocated copy breaks after restart."""
    if bundle is None:
        return ""
    text = str(bundle)
    if "/AppTranslocation/" in text or text.startswith("/Volumes/"):
        return (
            f"Drag {APP_NAME} into your Applications folder, then open it from there.\n\n"
            "(It can't run from the download or the disk image: it would stop after a restart.)"
        )
    return ""


def agent_command(*args: str) -> list[str]:
    """The same binary runs the agent / helpers (frozen), or ``python -m meelmate_print``."""
    if is_frozen():
        return [sys.executable, *args]
    return [sys.executable, "-m", "meelmate_print", *args]


def package_root() -> Path:
    """Working directory for children: a real folder (frozen modules live in an archive)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def seed_config_path() -> Path | None:
    """config.yaml baked into the app by ``build.sh --bake-config`` (one shop's build)."""
    if not is_frozen():
        return None
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    for candidate in (base / "config.yaml", base.parent / "Resources" / "config.yaml"):
        if candidate.is_file():
            return candidate
    return None


def rotate_log(path: Path, max_bytes: int = LOG_MAX_BYTES) -> None:
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


# --- config edits (raw yaml dict, other keys kept) ----------------------------------


def default_agent_id(hostname: str | None = None) -> str:
    raw = (hostname or socket.gethostname() or "mac").split(".")[0].lower()
    slug = re.sub(r"[^a-z0-9_-]+", "-", raw).strip("-")[:48]
    return slug or "mac"


def clean_agent_id(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", (value or "").strip().lower()).strip("-")[:64]
    return slug


def has_token(raw: dict) -> bool:
    token = str(raw.get("token") or "").strip()
    return bool(token) and not token.startswith("REPLACE")


def set_connection(raw: dict, *, api_base: str, token: str, agent_id: str) -> dict:
    out = dict(raw)
    out["api_base"] = api_base.strip().rstrip("/")
    out["token"] = token.strip()
    out["agent_id"] = clean_agent_id(agent_id) or default_agent_id()
    out.setdefault("transport", "none")
    out.setdefault("paper", 58)
    out.setdefault("poll_seconds", 2)
    out.setdefault("heartbeat_seconds", 10)
    out.setdefault("printer_check_seconds", 30)
    return out


def set_bluetooth_printer(raw: dict, *, address: str, name: str) -> dict:
    out = dict(raw)
    bt = dict(out.get("bluetooth") or {})
    bt.update({"method": "rfcomm", "address": address, "channel": 0})
    bt.setdefault("drain_seconds", 1.0)
    out["bluetooth"] = bt
    out["transport"] = "bluetooth"
    out["device_label"] = name[:120] or "bluetooth-printer"
    return out


def set_usb_printer(raw: dict) -> dict:
    out = dict(raw)
    usb = dict(out.get("usb") or {})
    usb.setdefault("vendor_id", 0x0456)  # Food Chow / HOIN lab default
    usb.setdefault("product_id", 0x0808)
    out["usb"] = usb
    out["transport"] = "usb"
    out["device_label"] = "usb-printer"
    return out


def parse_host_port(text: str) -> tuple[str, int]:
    text = (text or "").strip()
    if not text:
        raise ValueError("Type the printer's IP address, e.g. 192.168.1.50")
    host, _, port = text.partition(":")
    host = host.strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise ValueError(f"{text!r} is not an IP address or host name")
    try:
        number = int(port) if port else 9100
    except ValueError as exc:
        raise ValueError(f"Port {port!r} is not a number") from exc
    if not 0 < number < 65536:
        raise ValueError(f"Port {number} is out of range")
    return host, number


def set_network_printer(raw: dict, *, host: str, port: int) -> dict:
    out = dict(raw)
    net = dict(out.get("network") or {})
    net.update({"host": host, "port": port})
    net.setdefault("timeout", 5.0)
    out["network"] = net
    out["transport"] = "network"
    out["device_label"] = f"{host}:{port}"
    return out


def printer_choice(raw: dict) -> tuple[str, str]:
    """("bluetooth", address) | ("usb", "") | ("network", "host:port") | ("none", "")."""
    transport = str(raw.get("transport") or "none").lower()
    if transport in ("bluetooth", "bt", "serial"):
        return "bluetooth", str((raw.get("bluetooth") or {}).get("address") or "").upper()
    if transport == "usb":
        return "usb", ""
    if transport in ("network", "wifi"):
        net = raw.get("network") or {}
        return "network", f"{net.get('host') or ''}:{net.get('port') or 9100}"
    if transport in ("auto", "both", "dry-run"):
        return transport, ""
    return "none", ""


# --- connect check (the first ping) -------------------------------------------------


class ConnectError(RuntimeError):
    pass


def check_connection(
    api_base: str, token: str, agent_id: str, *, post: Callable | None = None, version: str = ""
) -> dict:
    """POST a heartbeat with the new token: proves server + token, and makes the app show
    up live in Admin → Printer straight away. Returns ``shop`` ({name, slug})."""
    if post is None:
        import requests

        post = requests.post
    url = f"{api_base.strip().rstrip('/')}/print-jobs/agent/heartbeat/"
    body = {
        "agent_id": clean_agent_id(agent_id) or default_agent_id(),
        "device_label": "",
        "transport": "none",
        "os_name": "darwin",
        "agent_version": version,
        "printer_status": "unknown",
        "meta": {"app": "mac", "printer_error": "No printer chosen yet"},
    }
    headers = {"Authorization": f"PrintAgent {token.strip()}", "Accept": "application/json"}
    try:
        res = post(url, json=body, headers=headers, timeout=(5, 10))
    except Exception as exc:
        host = re.sub(r"^https?://", "", api_base).split("/")[0]
        raise ConnectError(
            f"Can't reach {host}. Check the internet connection and the server address.\n\n{exc}"
        ) from exc
    if res.status_code in (401, 403):
        raise ConnectError(
            "MeelMate did not accept this token. Copy it again from Superadmin → Printer."
        )
    try:
        payload = res.json()
    except Exception as exc:
        raise ConnectError(
            f"The server answered HTTP {res.status_code}, not MeelMate. Check the server address."
        ) from exc
    if res.status_code >= 400 or not payload.get("ok", False):
        msg = ((payload.get("error") or {}).get("message")) or f"HTTP {res.status_code}"
        raise ConnectError(f"MeelMate said: {msg}")
    data = payload.get("data") or {}
    shop = data.get("shop") if isinstance(data, dict) else None
    return shop if isinstance(shop, dict) else {"name": "", "slug": ""}


# --- menu text -------------------------------------------------------------------------


def _short(text: str, n: int = 64) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _local_time(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return when.strftime("%I:%M %p").lstrip("0")


def menu_view(
    status: dict | None,
    *,
    configured: bool,
    agent_running: bool,
    restart_in: float | None = None,
    agent_error: str = "",
) -> dict[str, str]:
    """Menu lines + icon tone from status.json (print-agent.md § Menu).

    tone: online (green) · offline (amber: app up, printer not) · error (red: not
    connected / agent down) · idle (grey: starting)."""
    if not configured:
        return {
            "tone": "error",
            "connection": "Not connected — choose Connect to MeelMate…",
            "connection_tip": "",
            "printer": "",
            "printer_tip": "",
            "last": "",
            "tooltip": f"{APP_NAME}: not connected",
        }
    if not agent_running:
        wait = f" — restarting in {int(restart_in)}s" if restart_in else ""
        return {
            "tone": "error",
            "connection": f"Print agent stopped{wait}",
            "connection_tip": agent_error,
            "printer": _short(agent_error) if agent_error else "",
            "printer_tip": agent_error,
            "last": "",
            "tooltip": f"{APP_NAME}: agent stopped",
        }
    st = status or {}
    if not st or st.get("state") == "starting":
        return {
            "tone": "idle", "connection": "Starting…", "connection_tip": "", "printer": "",
            "printer_tip": "", "last": "", "tooltip": f"{APP_NAME}: starting",
        }

    shop = (st.get("shop") or {}).get("name") or ""
    if st.get("api_ok"):
        connection = f"Connected · {shop}" if shop else "Connected to MeelMate"
        connection_tip = ""
    else:
        connection = f"Not connected — {_short(st.get('api_error') or 'no answer', 48)}"
        connection_tip = st.get("api_error") or ""

    pstatus = st.get("printer_status") or "unknown"
    name = st.get("printer_name") or ""
    perr = st.get("printer_error") or ""
    if pstatus == "online":
        printer = f"Printer online · {name}" if name else "Printer online"
    elif pstatus == "offline":
        printer = f"Printer offline — {_short(perr, 48)}" if perr else "Printer offline"
    elif "No printer chosen" in perr:
        printer = "No printer chosen — use Printer ▸"
    else:
        printer = "Checking printer…" if not perr else _short(perr)

    last = ""
    job = st.get("last_job") or None
    if job:
        when = _local_time(job.get("at"))
        if job.get("status") == "printed":
            last = f"Last: {job.get('label')} printed {when}".rstrip()
        else:
            last = f"Last: {job.get('label')} failed {when}".rstrip()

    if not st.get("api_ok"):
        tone = "error"
    elif pstatus == "online":
        tone = "online"
    else:
        tone = "offline"
    tooltip = f"{APP_NAME}: {connection} · {printer}"
    return {
        "tone": tone,
        "connection": connection,
        "connection_tip": connection_tip,
        "printer": printer,
        "printer_tip": perr,
        "last": last,
        "tooltip": tooltip,
    }


# --- agent supervisor ------------------------------------------------------------------


def last_log_line(path: Path, max_bytes: int = 4096) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            lines = [ln.strip() for ln in fh.read().decode("utf-8", "replace").splitlines()]
    except OSError:
        return ""
    lines = [ln for ln in lines if ln]
    return lines[-1] if lines else ""


class AgentSupervisor:
    """Runs ``--run`` as a child, restarts it with backoff when it exits, kills it when
    status.json goes stale (hung Bluetooth call)."""

    def __init__(
        self,
        command: Callable[[], list[str]],
        *,
        log_file: Path,
        status_file: Path,
        popen: Callable[..., Any] = subprocess.Popen,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        cwd: str | None = None,
    ):
        self.command = command
        self.log_file = log_file
        self.status_file = status_file
        self.popen = popen
        self.clock = clock
        self.wall = wall
        self.cwd = cwd
        self.proc = None
        self.started_at = 0.0
        self.failures = 0
        self.restart_at: float | None = None
        self.enabled = False
        self.last_error = ""

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def restart_in(self) -> float | None:
        if self.restart_at is None:
            return None
        return max(0.0, self.restart_at - self.clock())

    def start(self) -> None:
        self.enabled = True
        self.restart_at = None
        if self.running:
            return
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_file, "ab", buffering=0)
        try:
            self.proc = self.popen(
                self.command(), stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, cwd=self.cwd, env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
        finally:
            log.close()
        self.started_at = self.clock()

    def stop(self, timeout: float = 5.0) -> None:
        self.enabled = False
        self.restart_at = None
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)

    def restart(self) -> None:
        self.stop()
        self.failures = 0
        self.last_error = ""
        self.start()

    def _status_age(self) -> float | None:
        try:
            return self.wall() - self.status_file.stat().st_mtime
        except OSError:
            return None

    def poll(self) -> None:
        """Call about once a second from the UI timer."""
        if not self.enabled:
            return
        now = self.clock()
        if self.proc is not None:
            code = self.proc.poll()
            if code is None:
                age = self._status_age()
                if now - self.started_at > STALE_STATUS_SECONDS and (
                    age is None or age > STALE_STATUS_SECONDS
                ):
                    self.last_error = "Print agent stopped answering; restarted it."
                    self.proc.kill()
                    self.proc.wait(timeout=2)
                    self._schedule(now, ran=now - self.started_at)
                return
            self.last_error = last_log_line(self.log_file) or f"exit code {code}"
            self._schedule(now, ran=now - self.started_at)
            return
        if self.restart_at is not None and now >= self.restart_at:
            self.restart_at = None
            self.start()

    def _schedule(self, now: float, *, ran: float) -> None:
        self.proc = None
        self.failures = 1 if ran >= HEALTHY_RUN_SECONDS else self.failures + 1
        delay = BACKOFF_SECONDS[min(self.failures, len(BACKOFF_SECONDS)) - 1]
        self.restart_at = now + delay


# --- login item (LaunchAgent) -------------------------------------------------------------


def launch_agent_plist(executable: str, log_dir: Path) -> dict:
    return {
        "Label": LABEL,
        "ProgramArguments": [executable],
        "RunAtLoad": True,
        # Restart after a crash, not after Quit (exit 0).
        "KeepAlive": {"SuccessfulExit": False},
        "LimitLoadToSessionType": "Aqua",
        "ProcessType": "Interactive",
        "StandardOutPath": str(log_dir / "app.log"),
        "StandardErrorPath": str(log_dir / "app.log"),
    }


def login_item_program(path: Path | None = None) -> str:
    path = path or launch_agent_path()
    try:
        data = plistlib.loads(path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return ""
    args = data.get("ProgramArguments") or []
    return str(args[0]) if args else ""


def login_item_enabled(executable: str, path: Path | None = None) -> bool:
    return login_item_program(path) == executable


def _launchctl(*args: str) -> int:
    proc = subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)
    return proc.returncode


def stop_legacy_agent(executable: str, path: Path | None = None) -> bool:
    """The AppleScript-era app ran a headless agent under the same label. 0.6.0 replaces it
    (one agent per Mac). Never boots out the job we are running under."""
    program = login_item_program(path)
    if not program or program == executable:
        return False
    if os.environ.get("XPC_SERVICE_NAME") == LABEL:
        return False
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    if "Contents/Resources/agent/meelmate-print" in program:
        subprocess.run(["pkill", "-f", program], capture_output=True, check=False)
    return True


def set_login_item(enabled: bool, executable: str, path: Path | None = None) -> None:
    """Write / remove the plist only. launchd loads it at the next login; loading it now
    would start a second copy of the running app."""
    path = path or launch_agent_path()
    if enabled:
        stop_legacy_agent(executable, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        log_dir = log_path().parent
        log_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(launch_agent_plist(executable, log_dir)))
    elif path.exists() and login_item_program(path) == executable:
        path.unlink()


def open_settings(pane: str) -> None:
    urls = {
        "bluetooth": "x-apple.systempreferences:com.apple.BluetoothSettings",
        "bluetooth_privacy": "x-apple.systempreferences:com.apple.preference.security?Privacy_Bluetooth",
    }
    opener = shutil.which("open") or "/usr/bin/open"
    subprocess.run([opener, urls[pane]], capture_output=True, check=False)
