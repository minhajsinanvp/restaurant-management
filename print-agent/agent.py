"""
MealMate / OrderMate — Cashier print agent (Windows shop PC).

Polls DigitalOcean API for BILL print jobs, sends ESC/POS to local printer
on shop LAN (e.g. Epson TM-T82X at 192.168.x.x:9100).

Waiter KOTs are printed by the mobile app — this agent only handles bills.
"""

from __future__ import annotations

import json
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        example = Path(__file__).resolve().parent / "config.example.json"
        print(f"Missing {CONFIG_PATH}")
        print(f"Copy {example.name} → config.json and edit API URL + login.")
        sys.exit(1)
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def api_request(
    base: str,
    path: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict | None = None,
    timeout: float = 20,
) -> dict | list:
    url = base.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode("utf-8")
            if not raw:
                return {}
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} {path}: {err_body}") from e


def login(cfg: dict) -> str:
    if cfg.get("access_token"):
        return cfg["access_token"]
    data = api_request(
        cfg["api_base"],
        "/auth/login",
        method="POST",
        body={
            "username": cfg["username"],
            "password": cfg["password"],
            **({"tenant_slug": cfg["tenant_slug"]} if cfg.get("tenant_slug") else {}),
        },
    )
    token = data.get("access")
    if not token:
        raise RuntimeError("Login failed — no access token")
    return token


def unwrap_list(data: dict | list) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "results" in data:
        return data["results"]
    return []


def text_to_escpos(text: str, *, cut: bool = True) -> bytes:
    """Minimal ESC/POS: init + plain text + feed + full cut."""
    parts: list[bytes] = [
        b"\x1b\x40",  # init
        b"\x1b\x61\x00",  # left align
    ]
    for line in text.splitlines():
        # CP437-ish: replace common Indian currency / keep ASCII-safe
        safe = (
            line.replace("₹", "Rs.")
            .replace("—", "-")
            .replace("–", "-")
            .encode("cp437", errors="replace")
        )
        parts.append(safe + b"\n")
    parts.append(b"\n\n")
    if cut:
        parts.append(b"\x1d\x56\x00")  # full cut
    return b"".join(parts)


def send_to_printer(host: str, port: int, payload: bytes, timeout: float = 8) -> None:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(payload)


def process_job(cfg: dict, token: str, job: dict) -> None:
    job_id = job["id"]
    host = job.get("printer_host") or cfg.get("fallback_printer_host")
    port = int(job.get("printer_port") or cfg.get("fallback_printer_port") or 9100)
    if not host:
        api_request(
            cfg["api_base"],
            f"/print-jobs/{job_id}/ack/",
            method="POST",
            token=token,
            body={"status": "FAILED", "error": "No printer host on job"},
        )
        print(f"  FAIL {job_id[:8]} — no printer host")
        return

    api_request(
        cfg["api_base"],
        f"/print-jobs/{job_id}/ack/",
        method="POST",
        token=token,
        body={"status": "PRINTING"},
    )
    try:
        raw = text_to_escpos(job.get("payload") or "")
        send_to_printer(host, port, raw)
        api_request(
            cfg["api_base"],
            f"/print-jobs/{job_id}/ack/",
            method="POST",
            token=token,
            body={"status": "DONE"},
        )
        # Heartbeat if we know printer id
        printer_id = job.get("printer")
        if printer_id:
            try:
                api_request(
                    cfg["api_base"],
                    f"/printers/{printer_id}/heartbeat/",
                    method="POST",
                    token=token,
                    body={},
                )
            except Exception:
                pass
        print(f"  OK   bill → {host}:{port}  ({job.get('table_name') or ''})")
    except Exception as e:
        err = str(e)[:200]
        api_request(
            cfg["api_base"],
            f"/print-jobs/{job_id}/ack/",
            method="POST",
            token=token,
            body={"status": "FAILED", "error": err},
        )
        print(f"  FAIL {host}:{port} — {err}")


def normalize_api_base(raw: str) -> str:
    base = raw.rstrip("/")
    if not base.endswith("/api"):
        base = base + "/api"
    return base


def main() -> None:
    cfg = load_config()
    api_base = normalize_api_base(cfg["api_base"])
    cfg["api_base"] = api_base
    poll = float(cfg.get("poll_seconds") or 2)
    print("MealMate Cashier Print Agent")
    print(f"  API:  {api_base}")
    print(f"  Poll: {poll}s  (BILL jobs only)")
    print("  Flow: QUEUED → PRINTING → DONE/FAILED (ack)")
    print("  Ctrl+C to stop\n")

    token = login(cfg)
    print("  Logged in.\n")

    while True:
        try:
            data = api_request(
                api_base,
                "/print-jobs/?status=QUEUED&kind=BILL",
                token=token,
            )
            jobs = unwrap_list(data)
            if jobs:
                print(f"  {len(jobs)} bill job(s)…")
            for job in jobs:
                process_job(cfg, token, job)
        except KeyboardInterrupt:
            print("\nStopped.")
            return
        except Exception as e:
            msg = str(e)
            print(f"  poll error: {msg}")
            if "401" in msg or "revoked" in msg.lower() or "credentials" in msg.lower():
                try:
                    token = login(cfg)
                    print("  Re-logged in.")
                except Exception as le:
                    print(f"  re-login failed: {le}")
        time.sleep(poll)


if __name__ == "__main__":
    main()
