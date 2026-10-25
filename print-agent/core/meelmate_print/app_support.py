"""Print app logic shared by the Mac and Windows apps (0.10.0): run one agent child per
printer, restart it with backoff, kill it when it stops answering. No AppKit / Win32 here;
tests cover it. See print-agent.md § Several printers.
"""
from __future__ import annotations

import os
import platform
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from meelmate_print.config import enabled_printers, has_printers_list, printer_signature

APP_NAME = "MeelMate Print"
DEFAULT_API_BASE = "https://api.meelmate.in/api/v1"  # :8000 (old example) is closed

BACKOFF_SECONDS = (2, 5, 10, 30)
HEALTHY_RUN_SECONDS = 60  # a child that ran this long resets the backoff
STALE_STATUS_SECONDS = 90  # status.json not rewritten for this long = hung agent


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
                stdin=subprocess.DEVNULL, cwd=self.cwd, env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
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


class Fleet:
    """One ``AgentSupervisor`` per enabled printer. ``sync(raw)`` starts printers that are
    new, stops removed or paused ones and restarts only those whose settings changed, so
    the other printers keep printing."""

    def __init__(
        self,
        command_for: Callable[[str], list[str]],
        *,
        status_dir: Path,
        log_dir: Path,
        popen: Callable[..., Any] = subprocess.Popen,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        cwd: str | None = None,
    ):
        self.command_for = command_for
        self.status_dir = status_dir
        self.log_dir = log_dir
        self.popen = popen
        self.clock = clock
        self.wall = wall
        self.cwd = cwd
        self.supervisors: dict[str, AgentSupervisor] = {}
        self._signatures: dict[str, str] = {}

    def status_file(self, printer_id: str) -> Path:
        return self.status_dir / f"{printer_id}.json"

    def log_file(self, printer_id: str) -> Path:
        return self.log_dir / f"printer-{printer_id}.log"

    def _supervisor(self, printer_id: str) -> AgentSupervisor:
        return AgentSupervisor(
            lambda: self.command_for(printer_id),
            log_file=self.log_file(printer_id),
            status_file=self.status_file(printer_id),
            popen=self.popen,
            clock=self.clock,
            wall=self.wall,
            cwd=self.cwd,
        )

    def sync(self, raw: dict) -> None:
        wanted = {e["id"]: printer_signature(raw, e) for e in enabled_printers(raw)}
        for printer_id in list(self.supervisors):
            if printer_id not in wanted:
                self.supervisors.pop(printer_id).stop()
                self._signatures.pop(printer_id, None)
        for printer_id, signature in wanted.items():
            sup = self.supervisors.get(printer_id)
            if sup is None:
                sup = self.supervisors[printer_id] = self._supervisor(printer_id)
                sup.start()
            elif self._signatures.get(printer_id) != signature:
                sup.restart()
            elif not sup.enabled:
                sup.start()
            self._signatures[printer_id] = signature

    def poll(self) -> None:
        for sup in list(self.supervisors.values()):
            sup.poll()

    def pause(self, printer_id: str) -> None:
        """Stop one printer for a moment (a test page needs the USB / Bluetooth link)."""
        sup = self.supervisors.get(printer_id)
        if sup is not None:
            sup.stop()

    def resume(self, printer_id: str) -> None:
        sup = self.supervisors.get(printer_id)
        if sup is not None and not sup.enabled:
            sup.start()

    def stop_all(self) -> None:
        for sup in self.supervisors.values():
            sup.stop()
        self.supervisors.clear()
        self._signatures.clear()

    def running(self, printer_id: str) -> bool:
        sup = self.supervisors.get(printer_id)
        return bool(sup and sup.running)

    def pid(self, printer_id: str) -> int | None:
        sup = self.supervisors.get(printer_id)
        return getattr(sup.proc, "pid", None) if sup is not None else None


# --- connection + config edits (shared by the Mac and Windows apps) ------------------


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
    if not has_printers_list(out):
        out.setdefault("transport", "none")
        out.setdefault("paper", 58)
    out.setdefault("poll_seconds", 2)
    out.setdefault("heartbeat_seconds", 10)
    out.setdefault("printer_check_seconds", 30)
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


def worst_tone(tones: list[str]) -> str:
    """Menu-bar dot for several printers: the worst one shows (red > amber > grey > green)."""
    for tone in ("error", "offline", "idle", "online"):
        if tone in tones:
            return tone
    return "idle"


class ConnectError(RuntimeError):
    pass


def check_connection(
    api_base: str,
    token: str,
    agent_id: str,
    *,
    post: Callable | None = None,
    version: str = "",
    os_name: str = "",
    app: str = "mac",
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
        "os_name": os_name or platform.system().lower() or "unknown",
        "agent_version": version,
        "printer_status": "unknown",
        "meta": {"app": app, "printer_error": "No printer chosen yet"},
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


