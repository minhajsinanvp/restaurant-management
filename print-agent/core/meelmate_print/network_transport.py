"""WiFi / network ESC/POS — jubail-style TCP :9100 raw socket.

Many Food Chow / HOIN units expose a LAN port (default 9100) that accepts
the same ESC/POS bytes as Bluetooth/USB. More reliable than macOS SPP when
the printer is on cafe WiFi.
"""
from __future__ import annotations

import socket


class NetworkTransportError(RuntimeError):
    pass


class NetworkTransport:
    def __init__(self, host: str, port: int = 9100, timeout: float = 5.0):
        self.host = (host or "").strip()
        self.port = int(port)
        self.timeout = float(timeout)
        if not self.host:
            raise NetworkTransportError("network.host is empty")

    @property
    def mode(self) -> str:
        return "network"

    def open(self) -> None:
        print(f"  network open {self.host}:{self.port}")
        # Prove connect works
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                pass
        except OSError as exc:
            raise NetworkTransportError(
                f"Network printer {self.host}:{self.port} not reachable: {exc}"
            ) from exc

    def write(self, data: bytes) -> int:
        payload = data if data.startswith(b"\x1b\x40") else (b"\x1b\x40" + data)
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            err = NetworkTransportError(f"Network printer {self.host}:{self.port} not reachable: {exc}")
            err.nothing_sent = True  # 1.2.7: no connection, not a byte sent
            raise err from exc
        try:
            with sock:
                sock.sendall(payload)
        except OSError as exc:
            raise NetworkTransportError(
                f"Network print {self.host}:{self.port} failed: {exc}"
            ) from exc
        print(f"  network sent {len(payload)} bytes to {self.host}:{self.port}")
        return len(payload)

    def close(self) -> None:
        return

    def query_status(self, command: bytes, timeout: float = 1.0) -> bytes | None:
        """1.2.6: DLE EOT request + one answer byte on a short connection of its own (port
        9100 is two-way). None = no answer within ``timeout``. Never raises."""
        try:
            with socket.create_connection(
                (self.host, self.port), timeout=min(self.timeout, 3.0)
            ) as sock:
                sock.settimeout(timeout)
                sock.sendall(command)
                data = sock.recv(16)
        except OSError:
            return None
        return data or None

    def probe(self) -> tuple[bool, str]:
        where = f"{self.host}:{self.port}"
        try:
            with socket.create_connection((self.host, self.port), timeout=min(self.timeout, 3.0)):
                pass
        except OSError as exc:
            return False, f"Network printer {where} not reachable: {exc}"
        return True, where
