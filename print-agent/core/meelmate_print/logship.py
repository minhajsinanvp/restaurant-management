"""Print app log upload + restart markers (agent 1.2.6, print-agent.md § Freeze-proof USB + log
upload). The supervisor writes ``restarted-<printer id>.json`` next to the logs when it had to
kill a frozen child (or a child crashed); the next child uploads this printer's log and the app
log once and deletes the marker. Superadmin can also ask for the log (heartbeat ``send_log``).

No platform code, stdlib only; tests cover it.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG_MAX_BYTES = 5 * 1024 * 1024  # rotate a log over this at start; one ``.1`` file kept
UPLOAD_MAX_BYTES = 250 * 1024  # text sent to the server (it keeps <= 256 KiB)
APP_LOG_SHARE = 64 * 1024  # the app log's part (at most a quarter) when the printer log is long
APP_LOG_NAME = "print-agent.log"
LOG_FILE_ENV = "MEELMATE_PRINT_LOG_FILE"  # the supervisor tells the child its log file

REASONS = ("requested", "restarted_after_freeze", "crash")


def rotate_log(path: Path, max_bytes: int = LOG_MAX_BYTES) -> None:
    """``x.log`` over ``max_bytes`` → ``x.log.1`` (the older ``.1`` goes). Never raises (a file
    still open on Windows can't be renamed: try again next start)."""
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


def marker_path(log_file: Path) -> Path:
    """``logs/printer-<id>.log`` → ``logs/restarted-<id>.json``."""
    stem = log_file.name
    if stem.endswith(".log"):
        stem = stem[:-4]
    if stem.startswith("printer-"):
        stem = stem[len("printer-"):]
    return log_file.with_name(f"restarted-{stem}.json")


def write_marker(path: Path, reason: str, *, detail: str = "", wall: float | None = None) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        at = datetime.fromtimestamp(wall if wall is not None else time.time(), timezone.utc)
        body = {"reason": reason, "at": at.isoformat(timespec="seconds"), "detail": detail[:300]}
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def read_marker(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    reason = data.get("reason")
    data["reason"] = reason if reason in REASONS else "crash"
    return data


def remove_marker(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# --- text for the upload ------------------------------------------------------------------


def strip_secrets(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    """Hide the shop token wherever it shows (the server masks again before saving)."""
    for secret in secrets:
        secret = (secret or "").strip()
        if len(secret) >= 6:
            text = text.replace(secret, "***")
    text = re.sub(r"(PrintAgent\s+)[^\s\"',}]+", r"\1***", text)
    text = re.sub(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n,}]+", r"\1***", text)
    text = re.sub(r"(?i)([\"']?\btoken[\"']?\s*[:=]\s*)([\"']?)[^\s\"',}]+", r"\1\2***", text)
    return text


def _tail_bytes(path: Path, max_bytes: int) -> bytes:
    if max_bytes <= 0:
        return b""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read(max_bytes)
            cut = size > max_bytes
    except OSError:
        return b""
    if cut:  # drop the partial first line
        nl = data.find(b"\n")
        data = data[nl + 1:] if nl >= 0 else b""
    # Windows writes "\r\n" (text-mode stdout); upload plain "\n" lines so the log reads the
    # same from every computer (found by the Windows CI run, 2026-11-10).
    return data.replace(b"\r\n", b"\n")


def _tail_of(paths: list[Path], max_bytes: int) -> bytes:
    """Newest ``max_bytes`` of the files read one after another (oldest file first)."""
    out = b""
    for path in reversed(paths):  # newest first, fill backwards
        room = max_bytes - len(out)
        if room <= 0:
            break
        chunk = _tail_bytes(path, room)
        if chunk and not chunk.endswith(b"\n"):
            chunk += b"\n"
        out = chunk + out
    if len(out) > max_bytes:
        out = out[len(out) - max_bytes:]
        nl = out.find(b"\n")
        out = out[nl + 1:] if nl >= 0 else b""
    return out


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def build_log_text(
    printer_log: Path | None,
    app_log: Path | None = None,
    *,
    secrets: list[str] | tuple[str, ...] = (),
    limit: int = UPLOAD_MAX_BYTES,
    header: str = "",
) -> str:
    """This printer's log (``.1`` then current) + the app log, newest lines kept, total
    <= ``limit`` bytes (UTF-8), secrets stripped, each part under a ``=====`` header."""
    parts: list[tuple[str, list[Path]]] = []
    if printer_log is not None:
        files = [p for p in (printer_log.with_name(printer_log.name + ".1"), printer_log) if p.exists()]
        parts.append((f"===== printer log: {' + '.join(p.name for p in files) or printer_log.name} =====", files))
    if app_log is not None:
        files = [p for p in (app_log.with_name(app_log.name + ".1"), app_log) if p.exists()]
        parts.append((f"===== app log: {' + '.join(p.name for p in files) or app_log.name} =====", files))

    head = (header.rstrip("\n") + "\n") if header else ""
    room = limit - len(head.encode("utf-8")) - sum(len(t.encode("utf-8")) + 2 for t, _ in parts)
    room = max(room, 0)
    # The app log gets up to APP_LOG_SHARE (or what it needs); the printer log the rest.
    budgets: list[int] = []
    if len(parts) == 2:
        app_need = sum(_size(p) for p in parts[1][1])
        app_budget = min(app_need, APP_LOG_SHARE, room // 4)
        printer_need = sum(_size(p) for p in parts[0][1])
        printer_budget = room - app_budget
        if printer_need < printer_budget:  # short printer log: give the app log the rest
            app_budget = min(app_need, room - printer_need)
            printer_budget = room - app_budget
        budgets = [printer_budget, app_budget]
    elif parts:
        budgets = [room]

    out = head
    for (title, files), budget in zip(parts, budgets):
        body = _tail_of(files, budget).decode("utf-8", "replace") if files else "(no log yet)\n"
        out += f"{title}\n{body}"
        if not out.endswith("\n"):
            out += "\n"
    out = strip_secrets(out, secrets)
    data = out.encode("utf-8")
    if len(data) > limit:  # stripping never grows much, but keep the promise
        data = data[len(data) - limit:]
        out = data.decode("utf-8", "ignore")
    return out
