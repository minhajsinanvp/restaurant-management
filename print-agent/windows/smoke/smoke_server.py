"""Pretend MeelMate API + pretend network printer for the Windows smoke test
(.github/workflows/print-app-windows-smoke.yml, smoke_test.py). Standard library only.

API (http://127.0.0.1:<api_port>/api/v1/print-jobs/...), answering like the real server
(backend/apps/printjobs/views.py, envelope ``{"ok": true, "data": ..., "meta": {...}}``):

- GET  ``print-jobs/?status=pending&agent_id=..``  claim + return pending jobs
- POST ``print-jobs/<id>/ack/``                    printing | printed | failed
- POST ``print-jobs/agent/heartbeat/``             agent row + shop + paper_mm + 1.2.6/1.2.7 extras
- POST ``print-jobs/agent/log/``                   1.2.6 log upload
- POST ``print-jobs/agent/new-roll/``, ``agent/reprint-event/``

Every call needs ``Authorization: PrintAgent <token>`` (401 otherwise, like the real server).

Test control (the smoke driver only): ``/_smoke/job`` (queue a job), ``/_smoke/state``,
``/_smoke/printer`` (mode normal | stall | off).

Pretend printer: raw TCP (like a LAN ESC/POS printer on :9100). ``normal`` reads everything,
answers DLE EOT status requests with 0x12 (online, paper ok) and saves each slip to a file;
``stall`` accepts the connection but never reads a byte (a jammed printer); ``off`` = nothing
listening (printer switched off).
"""
from __future__ import annotations

import copy
import json
import re
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PREFIX = "/api/v1/print-jobs/"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class World:
    """Everything the pretend server knows; the driver reads it through ``snapshot()``."""

    def __init__(self, *, token: str, out_dir: Path, fixtures: Path):
        self.token = token
        self.out = out_dir
        self.fixtures = fixtures
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.heartbeats: list[dict] = []
        self.logs: list[dict] = []
        self.polls: list[dict] = []
        self.prints: list[dict] = []
        self.requests_seen: dict[str, int] = {}
        self.unknown: list[str] = []
        self.seq = 0
        (self.out / "printer").mkdir(parents=True, exist_ok=True)
        (self.out / "uploaded-logs").mkdir(parents=True, exist_ok=True)

    # --- jobs ----------------------------------------------------------------------------

    def add_job(self, fixture: str, *, repeat_lines: int = 1, label: str = "") -> dict:
        data = json.loads((self.fixtures / f"{fixture}.json").read_text(encoding="utf-8"))
        with self.lock:
            self.seq += 1
            seq = self.seq
        job_id = str(uuid.uuid4())
        payload = copy.deepcopy(data.get("payload") or {})
        number = f"SMOKE/{seq:04d}"
        if data.get("kind") == "expense_voucher":  # 1.2.8+
            payload["number"] = number
            for row in payload.get("rows") or []:
                if row.get("label") == "Voucher":
                    row["value"] = number
        if data.get("kind") == "bill":
            payload["invoice_number"] = number
            if repeat_lines > 1 and isinstance(payload.get("lines"), list):
                base = payload["lines"]
                payload["lines"] = [dict(base[i % len(base)], name=f"Item {i + 1} {base[i % len(base)]['name']}")
                                    for i in range(len(base) * repeat_lines)]
        job = {
            "id": job_id,
            "kind": data.get("kind"),
            "status": "pending",
            "station": None,
            "station_code": "",
            "station_name": "",
            "payload": payload,
            "attempts": 0,
            "error_message": "",
            "queued_at": now_iso(),
            "printed_at": None,
            # smoke bookkeeping (the real serializer has no such fields; the agent ignores them)
            "_number": number,
            "_label": label,
            "_acks": [],
            "_created": time.time(),
        }
        with self.lock:
            self.jobs[job_id] = job
        return self.public_job(job)

    @staticmethod
    def public_job(job: dict) -> dict:
        return {k: v for k, v in job.items() if not k.startswith("_")}

    def claim(self, agent_id: str, limit: int) -> list[dict]:
        out = []
        with self.lock:
            for job in sorted(self.jobs.values(), key=lambda j: j["_created"]):
                if job["status"] == "pending" and len(out) < limit:
                    job["status"] = "printing"
                    job["claimed_by"] = agent_id
                    job["attempts"] += 1
                    out.append(self.public_job(job))
        return out

    def ack(self, job_id: str, body: dict) -> dict | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            status = str(body.get("status") or "")
            job["_acks"].append({**body, "at": time.time()})
            # A printed job stays printed on a late printing / failed ack (real server, a49321f).
            if job["status"] != "printed":
                job["status"] = status
            if status == "printed":
                job["printed_at"] = now_iso()
            if status == "failed":
                job["error_message"] = str(body.get("error_message") or "")[:500]
            return self.public_job(job)

    # --- agents ----------------------------------------------------------------------------

    def heartbeat(self, body: dict) -> dict:
        hb = {**body, "at": time.time()}
        with self.lock:
            self.heartbeats.append(hb)
            self.heartbeats = self.heartbeats[-400:]
        agent_id = str(body.get("agent_id") or "")
        return {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, agent_id or "x")),
            "agent_id": agent_id,
            "device_label": body.get("device_label") or "",
            "transport": body.get("transport") or "",
            "os_name": body.get("os_name") or "",
            "agent_version": body.get("agent_version") or "",
            "printer_status": body.get("printer_status") or "unknown",
            "last_seen_at": now_iso(),
            "is_online": True,
            "stations": [],
            "branch": None,
            "meta": body.get("meta") or {},
            "shop": {"name": "Smoke Test Cafe", "slug": "smoke"},
            "paper_mm": 80,
            "prints": ["Bills", "KOTs"],
            "send_log": False,
            "paper": None,
            "backup_route": None,
            "kot_buzzer": False,
            "reprint_last_enabled": True,
            "self_check_enabled": False,
            "setup": None,
        }

    def log_upload(self, body: dict) -> dict:
        with self.lock:
            n = len(self.logs) + 1
        text = str(body.get("text") or "")
        name = f"upload-{n:02d}-{body.get('reason') or 'x'}.txt"
        (self.out / "uploaded-logs" / name).write_text(text, encoding="utf-8")
        entry = {
            "agent_id": body.get("agent_id"),
            "reason": body.get("reason"),
            "agent_version": body.get("agent_version"),
            "bytes": len(text.encode("utf-8")),
            "has_cr": "\r" in text,
            "file": name,
            "at": time.time(),
        }
        with self.lock:
            self.logs.append(entry)
        return {"id": str(uuid.uuid4()), "created_at": now_iso()}

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "now": time.time(),
                "jobs": {jid: {"status": j["status"], "number": j["_number"], "label": j["_label"],
                               "acks": list(j["_acks"]), "created": j["_created"],
                               "error_message": j["error_message"]}
                         for jid, j in self.jobs.items()},
                "heartbeats": list(self.heartbeats[-60:]),
                "logs": list(self.logs),
                "polls": list(self.polls[-20:]),
                "prints": list(self.prints),
                "requests_seen": dict(self.requests_seen),
                "unknown": list(self.unknown),
            }


# --- HTTP ----------------------------------------------------------------------------------


def make_handler(world: World, printer: "Printer"):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet; the driver prints what matters
            return

        def _send(self, code: int, body: dict) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def ok(self, data) -> None:
            self._send(200, {"ok": True, "data": data, "meta": {"request_id": "smoke"}})

        def err(self, code: int, kind: str, message: str) -> None:
            self._send(code, {"ok": False, "error": {"code": kind, "message": message},
                              "meta": {"request_id": "smoke"}})

        def body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception:
                return {}
            return data if isinstance(data, dict) else {}

        def authed(self) -> bool:
            if self.headers.get("Authorization", "") == f"PrintAgent {world.token}":
                return True
            self.err(401, "not_authenticated", "Authentication credentials were not provided.")
            return False

        def count(self, key: str) -> None:
            with world.lock:
                world.requests_seen[key] = world.requests_seen.get(key, 0) + 1

        # --- GET
        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/_smoke/state":
                return self.ok({**world.snapshot(), "printer_mode": printer.mode})
            if url.path == PREFIX:
                if not self.authed():
                    return
                self.count("poll")
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                with world.lock:
                    world.polls.append({**q, "at": time.time()})
                    world.polls = world.polls[-50:]
                try:
                    limit = max(1, min(int(q.get("limit") or 50), 200))
                except ValueError:
                    limit = 50
                return self.ok(world.claim(q.get("agent_id") or "", limit))
            with world.lock:
                world.unknown.append(f"GET {self.path}")
            return self.err(404, "not_found", "Not found.")

        # --- POST
        def do_POST(self):
            url = urlparse(self.path)
            body = self.body()
            if url.path == "/_smoke/job":
                job = world.add_job(str(body.get("fixture") or "bill_token"),
                                    repeat_lines=int(body.get("repeat_lines") or 1),
                                    label=str(body.get("label") or ""))
                return self.ok({"id": job["id"], "number": job["payload"].get("invoice_number")})
            if url.path == "/_smoke/printer":
                printer.set_mode(str(body.get("mode") or "normal"))
                return self.ok({"mode": printer.mode})
            if not url.path.startswith(PREFIX):
                with world.lock:
                    world.unknown.append(f"POST {self.path}")
                return self.err(404, "not_found", "Not found.")
            if not self.authed():
                return
            rest = url.path[len(PREFIX):]
            if rest == "agent/heartbeat/":
                self.count("heartbeat")
                if not body.get("agent_id"):
                    return self.err(400, "validation_error", "agent_id is required")
                return self.ok(world.heartbeat(body))
            if rest == "agent/log/":
                self.count("log")
                return self.ok(world.log_upload(body))
            if rest == "agent/new-roll/":
                self.count("new_roll")
                return self.ok({"agent_id": body.get("agent_id"), "paper": None})
            if rest == "agent/reprint-event/":
                self.count("reprint_event")
                return self.ok({"logged": True})
            parts = rest.strip("/").split("/")
            if len(parts) == 2 and parts[1] == "ack":
                self.count("ack")
                job = world.ack(parts[0], body)
                if job is None:
                    return self.err(404, "not_found", "Print job not found")
                return self.ok(job)
            with world.lock:
                world.unknown.append(f"POST {self.path}")
            return self.err(404, "not_found", "Not found.")

    return Handler


# --- pretend printer ------------------------------------------------------------------------


class Printer:
    def __init__(self, world: World, host: str = "127.0.0.1", port: int = 9100):
        self.world = world
        self.host, self.port = host, port
        self.mode = "off"
        self.lock = threading.Lock()
        self.listener: socket.socket | None = None
        self.stalled: list[socket.socket] = []
        self.n = 0

    def set_mode(self, mode: str) -> None:
        mode = mode if mode in ("normal", "stall", "off") else "normal"
        with self.lock:
            old, self.mode = self.mode, mode
            if mode != "stall":
                for s in self.stalled:  # a jammed printer cleared: drop what it held
                    try:
                        s.close()
                    except OSError:
                        pass
                self.stalled = []
            if mode == "off" and self.listener is not None:
                try:
                    self.listener.close()
                except OSError:
                    pass
                self.listener = None
            if mode != "off" and self.listener is None:
                self._listen()
        print(f"[printer] mode {old} -> {mode}", flush=True)

    def _listen(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Small receive window, so a stalled printer pushes back on the sender quickly.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        s.bind((self.host, self.port))
        s.listen(16)
        self.listener = s
        threading.Thread(target=self._accept_loop, args=(s,), daemon=True).start()

    def _accept_loop(self, s: socket.socket) -> None:
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return  # listener closed (mode off)
            with self.lock:
                self.n += 1
                n, mode = self.n, self.mode
                if mode == "stall":
                    self.stalled.append(conn)
            if mode == "stall":
                continue  # never read: the sender's bytes pile up in the socket buffers
            threading.Thread(target=self._serve, args=(conn, n), daemon=True).start()

    def _serve(self, conn: socket.socket, n: int) -> None:
        data = bytearray()
        answered = 0
        conn.settimeout(30)
        try:
            while True:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
                # DLE EOT n -> one status byte each (0x12 = online, cover shut, paper ok)
                asked = len(re.findall(rb"\x10\x04[\x01-\x04]", bytes(data)))
                while answered < asked:
                    answered += 1
                    try:
                        conn.sendall(b"\x12")
                    except OSError:
                        pass
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
        raw = bytes(data)
        if len(raw) <= 3:  # a status request / probe, not a slip
            return
        name = f"slip-{n:03d}.bin"
        (self.world.out / "printer" / name).write_bytes(raw)
        text = raw.decode("latin-1")
        numbers = sorted({j["_number"] for j in self.world.jobs.values() if j["_number"] in text})
        with self.world.lock:
            self.world.prints.append({"conn": n, "bytes": len(raw), "file": name,
                                      "numbers": numbers, "at": time.time()})
        print(f"[printer] slip {name}: {len(raw)} bytes {numbers}", flush=True)


def start(*, token: str, out_dir: Path, fixtures: Path, api_port: int = 8765,
          printer_port: int = 9100, printer_mode: str = "normal") -> tuple[World, Printer, ThreadingHTTPServer]:
    world = World(token=token, out_dir=out_dir, fixtures=fixtures)
    printer = Printer(world, port=printer_port)
    printer.set_mode(printer_mode)
    httpd = ThreadingHTTPServer(("127.0.0.1", api_port), make_handler(world, printer))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return world, printer, httpd


if __name__ == "__main__":  # run by hand: python smoke_server.py <out dir> <fixtures dir>
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "smoke-out")
    fx = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[2] / "core" / "tests" / "fixtures")
    start(token="smoke-token", out_dir=out, fixtures=fx)
    print("pretend API http://127.0.0.1:8765/api/v1  printer 127.0.0.1:9100", flush=True)
    while True:
        time.sleep(3600)
