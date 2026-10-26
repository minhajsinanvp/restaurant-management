"""Act like an eSSL / ZKTeco push device over plain HTTP — biometric.md § Test without a device.

    python manage.py biometric_simulate --base-url http://localhost:8000 --serial TESTSIM0001 \\
        --users "7:Anu,8:Rafi" --punch 7 --punch 8@2026-10-27T09:05

Handshake → user upload (OPERLOG) → punches (ATTLOG) → one getrequest poll (any queued command
is printed and acked with ``Return=0``). Prints every request and reply. Sends nothing to a
non-local server unless ``--yes`` is given. Uses only the standard library (urllib).
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.management.base import BaseCommand, CommandError

from apps.biometric.drivers.base import DEVICE_USER_ID_RE
from apps.biometric.services import SERIAL_RE

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
PUSHVER = "2.0.36"
FIRMWARE = "Ver 8.0.4.2-sim"
TIMEOUT_SECONDS = 15
_SERVER_TIME_RE = re.compile(r"^ServerTime=(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s*$", re.M)
_COMMAND_RE = re.compile(r"^C:(\d+):(.*?)\s*$", re.M)
_NAME_UNSAFE_RE = re.compile(r"[\x00-\x1f\x7f]")


def parse_users(raw: str) -> list[tuple[str, str]]:
    """``"7:Anu,8:Rafi"`` → ``[("7", "Anu"), ("8", "Rafi")]``."""
    users = []
    for part in (raw or "").split(","):
        if not part.strip():
            continue
        pin, _, name = part.partition(":")
        pin = pin.strip()
        if not DEVICE_USER_ID_RE.match(pin):
            raise CommandError(f"--users: bad device ID {pin!r} (letters and digits, up to 32)")
        users.append((pin, _NAME_UNSAFE_RE.sub("", name).strip()[:24]))
    return users


def parse_punches(values: list[str]) -> list[tuple[str, datetime | None]]:
    """``7`` or ``7@2026-10-27T09:05`` (device local time) → ``(id, naive time | None = now)``."""
    punches = []
    for value in values or []:
        pin, _, when = value.partition("@")
        pin = pin.strip()
        if not DEVICE_USER_ID_RE.match(pin):
            raise CommandError(f"--punch: bad device ID {pin!r}")
        at = None
        if when.strip():
            try:
                at = datetime.strptime(when.strip(), "%Y-%m-%dT%H:%M")
            except ValueError:
                raise CommandError(f"--punch {value!r}: time must be YYYY-MM-DDTHH:MM") from None
        punches.append((pin, at))
    return punches


class Command(BaseCommand):
    help = "Simulate an eSSL / ZKTeco push (ADMS) attendance device against a MeelMate server."

    def add_arguments(self, parser):
        parser.add_argument("--base-url", required=True, help="e.g. http://localhost:8000")
        parser.add_argument("--serial", required=True, help="Device serial number (4–40 letters, digits, _ or -)")
        parser.add_argument(
            "--punch",
            action="append",
            default=[],
            metavar="ID[@YYYY-MM-DDTHH:MM]",
            help="A punch for this device user ID; time = device local time (default: now in the shop zone)",
        )
        parser.add_argument("--users", default="", help='Users the device reports, e.g. "7:Anu,8:Rafi"')
        parser.add_argument(
            "--tz",
            default="Asia/Kolkata",
            help="Shop time zone for the default punch time when the server sends no ServerTime",
        )
        parser.add_argument("--yes", action="store_true", help="Really send to a server that is not localhost")

    def handle(self, *args, **opts):
        base = (opts["base_url"] or "").strip().rstrip("/")
        parsed = urlparse(base)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise CommandError("--base-url must look like http://localhost:8000")
        serial = (opts["serial"] or "").strip().upper()
        if not SERIAL_RE.match(serial):
            raise CommandError("--serial: 4–40 letters, digits, _ or -")
        users = parse_users(opts["users"])
        punches = parse_punches(opts["punch"])
        try:
            fallback_tz = ZoneInfo(opts["tz"])
        except (ZoneInfoNotFoundError, ValueError):
            raise CommandError(f"--tz: unknown time zone {opts['tz']!r}") from None

        self.dry = parsed.hostname not in LOCAL_HOSTS and not opts["yes"]
        if self.dry:
            self.stdout.write(
                self.style.WARNING(f"Dry run: {parsed.hostname} is not this computer. Nothing is sent; add --yes to send.")
            )
        stamp = str(int(time.time()))

        # 1) handshake
        status, reply = self._send(
            "GET", base, "/iclock/cdata", {"SN": serial, "options": "all", "pushver": PUSHVER, "language": "69"}
        )
        if not self.dry and status != 200:
            self.stdout.write(
                self.style.WARNING(
                    "The server refused this device. An unknown serial is now a pending device: add it to a "
                    "shop (Admin → Attendance devices) or delete it in Superadmin → Biometric. Stopping."
                )
            )
            return
        found = _SERVER_TIME_RE.search(reply or "")
        if found:
            now_local = datetime.strptime(found.group(1), "%Y-%m-%d %H:%M:%S")
        else:
            now_local = datetime.now(fallback_tz).replace(tzinfo=None, microsecond=0)

        # 2) users the device "has" (OPERLOG upload)
        if users:
            body = "".join(
                f"USER PIN={pin}\tName={name}\tPri=0\tPasswd=\tCard=\tGrp=1\tTZ=0000000000000000\tVerify=0\n"
                for pin, name in users
            )
            self._send("POST", base, "/iclock/cdata", {"SN": serial, "table": "OPERLOG", "OpStamp": stamp}, body)

        # 3) punches (ATTLOG upload): PIN, time, status, verify, work code
        if punches:
            body = "".join(f"{pin}\t{(at or now_local):%Y-%m-%d %H:%M:%S}\t0\t1\t0\n" for pin, at in punches)
            self._send("POST", base, "/iclock/cdata", {"SN": serial, "table": "ATTLOG", "Stamp": stamp}, body)

        # 4) one heartbeat poll; ack whatever command comes back
        info = f"{FIRMWARE},{len(users)},0,{len(punches)},127.0.0.1"
        _status, reply = self._send("GET", base, "/iclock/getrequest", {"SN": serial, "INFO": info})
        commands = _COMMAND_RE.findall(reply or "")
        if commands:
            body = "".join(f"ID={cid}&Return=0&CMD={text.split(' ', 1)[0]}\n" for cid, text in commands)
            self._send("POST", base, "/iclock/devicecmd", {"SN": serial}, body)
        self.stdout.write(self.style.SUCCESS("Done (dry run)." if self.dry else "Done."))

    def _send(self, method: str, base: str, path: str, query: dict, body: str | None = None) -> tuple[int | None, str]:
        url = f"{base}{path}?{urlencode(query)}"
        self.stdout.write(f"\n→ {method} {url}")
        for line in (body or "").splitlines():
            self.stdout.write(f"    {line.replace(chr(9), ' ⇥ ')}")
        if self.dry:
            return None, ""
        req = urlrequest.Request(
            url,
            data=body.encode("utf-8") if body is not None else None,
            method=method,
            headers={"Content-Type": "text/plain", "User-Agent": "iClock Proxy/1.09 (meelmate simulate)"},
        )
        try:
            with urlrequest.urlopen(req, timeout=TIMEOUT_SECONDS) as res:  # noqa: S310 (http/https checked)
                status, text = res.status, res.read().decode("utf-8", "replace")
        except HTTPError as exc:
            status, text = exc.code, exc.read().decode("utf-8", "replace")
        except URLError as exc:
            raise CommandError(f"Can't reach {base}: {exc.reason}") from None
        self.stdout.write(f"← {status}")
        for line in text.splitlines():
            self.stdout.write(f"    {line.replace(chr(9), ' ⇥ ')}")
        return status, text
