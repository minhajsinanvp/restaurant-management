"""Pretend LAN printer for testing several printers with no hardware (0.10.0).

``python -m meelmate_print --virtual-printer 9101 --virtual-out /tmp/vp`` listens like a
WiFi / Ethernet ESC/POS printer (raw TCP, as ``network_transport`` sends) and saves each
slip as readable text: ``<out>/<n>-<time>.txt`` (+ the raw ``.bin``). Point a printer at
``127.0.0.1:9101`` (transport ``network``) and its tickets land there. Run one per port to
fake a counter, a kitchen and a bar printer. See print-agent.md § Several printers.
"""
from __future__ import annotations

import socket
import threading
import time
from pathlib import Path
from typing import Callable

ESC, GS, DLE = 0x1B, 0x1D, 0x10

# ESC <cmd> commands followed by a fixed number of argument bytes.
_ESC_ARGS = {
    0x40: 0,  # @ init
    0x32: 0,  # 2 default line spacing
    0x33: 1,  # 3 n line spacing
    0x61: 1,  # a n align
    0x45: 1,  # E n bold
    0x47: 1,  # G n double strike
    0x21: 1,  # ! n print mode
    0x2D: 1,  # - n underline
    0x4D: 1,  # M n font
    0x74: 1,  # t n code page
    0x52: 1,  # R n character set
    0x7B: 1,  # { n upside down
    0x64: 1,  # d n feed lines
    0x4A: 1,  # J n feed dots
    0x70: 3,  # p m t1 t2 drawer kick
}
# GS <cmd> commands followed by a fixed number of argument bytes.
_GS_ARGS = {
    0x21: 1,  # ! n character size
    0x42: 1,  # B n reverse
    0x48: 1,  # H n HRI position
    0x66: 1,  # f n HRI font
    0x68: 1,  # h n barcode height
    0x77: 1,  # w n barcode width
    0x4C: 2,  # L nL nH left margin
    0x57: 2,  # W nL nH print width
}


def escpos_to_text(data: bytes) -> str:
    """ESC/POS bytes → the text the paper would show (no layout: sizes / bold ignored).
    Cuts print as a ``~`` rule, drawer kicks as ``[OPEN DRAWER pin 2]``, QR codes as
    ``[QR <data>]``, raster images as ``[IMAGE]``."""
    out = bytearray()
    i, n = 0, len(data)

    def note(text: str) -> None:
        if out and not out.endswith(b"\n"):
            out.extend(b"\n")
        out.extend(text.encode("ascii", "replace") + b"\n")

    while i < n:
        b = data[i]
        if b == ESC and i + 1 < n:
            cmd = data[i + 1]
            if cmd == 0x70 and i + 2 < n:
                note(f"[OPEN DRAWER pin {'5' if data[i + 2] in (1, 0x31) else '2'}]")
            i += 2 + _ESC_ARGS.get(cmd, 0)
        elif b == GS and i + 1 < n:
            cmd = data[i + 1]
            if cmd == 0x56:  # V m [n] cut
                m = data[i + 2] if i + 2 < n else 0
                note("~" * 32)
                i += 4 if m in (65, 66) else 3
            elif cmd == 0x28 and i + 4 < n:  # ( k pL pH cn fn …
                size = data[i + 3] | (data[i + 4] << 8)
                body = data[i + 5 : i + 5 + size]
                if data[i + 2] == 0x6B and body[:3] == b"\x31\x50\x30":  # QR store data
                    note(f"[QR {body[3:].decode('ascii', 'replace')}]")
                i += 5 + size
            elif cmd == 0x76 and i + 7 < n:  # v 0 m xL xH yL yH raster image
                width = data[i + 4] | (data[i + 5] << 8)
                height = data[i + 6] | (data[i + 7] << 8)
                note("[IMAGE]")
                i += 8 + width * height
            elif cmd == 0x6B and i + 2 < n:  # k m … barcode (NUL-ended or length form)
                m = data[i + 2]
                if m <= 6:
                    end = data.find(b"\x00", i + 3)
                    i = n if end < 0 else end + 1
                else:
                    i += 4 + (data[i + 3] if i + 3 < n else 0)
                note("[BARCODE]")
            else:
                i += 2 + _GS_ARGS.get(cmd, 0)
        elif b == DLE and i + 2 < n and data[i + 1] == 0x04:  # DLE EOT n status request
            i += 3
        elif b == 0x0A:
            out.extend(b"\n")
            i += 1
        elif b < 0x20 or b == 0x7F:
            i += 1
        else:
            out.append(b if b < 0x80 else 0x3F)
            i += 1
    text = out.decode("ascii", "replace")
    return text if text.endswith("\n") or not text else text + "\n"


class VirtualPrinter:
    """Raw TCP listener; one connection = one slip (``network_transport`` connects per job)."""

    def __init__(
        self,
        out_dir: Path,
        *,
        host: str = "127.0.0.1",
        port: int = 9100,
        on_slip: Callable[[Path, str], None] | None = None,
        idle_seconds: float = 2.0,
    ):
        self.out_dir = Path(out_dir)
        self.host = host
        self.port = int(port)
        self.on_slip = on_slip
        self.idle_seconds = idle_seconds
        self.count = 0
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self) -> int:
        """Bind and listen; returns the port (``port=0`` picks a free one)."""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self.port = sock.getsockname()[1]
        return self.port

    def serve_forever(self) -> None:
        if self._sock is None:
            self.start()
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._receive, args=(conn,), daemon=True).start()

    def serve_in_background(self) -> threading.Thread:
        self.start()
        thread = threading.Thread(target=self.serve_forever, daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    def _receive(self, conn: socket.socket) -> None:
        chunks: list[bytes] = []
        conn.settimeout(self.idle_seconds)
        try:
            while True:
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            conn.close()
        data = b"".join(chunks)
        if data:
            self._save(data)

    def _save(self, data: bytes) -> None:
        with self._lock:
            self.count += 1
            stem = f"{self.count:03d}-{time.strftime('%H%M%S')}"
        text = escpos_to_text(data)
        path = self.out_dir / f"{stem}.txt"
        path.write_text(text, encoding="utf-8")
        (self.out_dir / f"{stem}.bin").write_bytes(data)
        if self.on_slip is not None:
            self.on_slip(path, text)


def parse_listen(value: str) -> tuple[str, int]:
    """``9101`` → 127.0.0.1:9101; ``0.0.0.0:9101`` listens on the network too."""
    host, _, port = str(value).strip().rpartition(":")
    return (host or "127.0.0.1"), int(port)


def run(listen: str, out_dir: str) -> None:
    host, port = parse_listen(listen)

    def show(path: Path, text: str) -> None:
        print(f"--- slip {path.name} ---\n{text}", flush=True)

    printer = VirtualPrinter(Path(out_dir), host=host, port=port, on_slip=show)
    printer.start()
    print(
        f"Pretend printer on {host}:{printer.port}, slips saved in {printer.out_dir}. "
        "Ctrl+C stops it.",
        flush=True,
    )
    try:
        printer.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        printer.stop()
