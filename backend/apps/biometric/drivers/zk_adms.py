"""eSSL / ZKTeco "push" (ADMS / iClock) driver — docs/v2/types/biometric.md § Device protocol.

Only text formats live here. The HTTP views are ``apps.biometric.iclock_views``.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import parse_qs

from .base import (
    DEVICE_USER_ID_RE,
    BoolRule,
    IntRule,
    Punch,
    StrRule,
    TemplateMapRule,
    clean_value,
    render,
    validate_settings_against,
)

CODE = "zk_adms"

# Base layer of the effective settings (profile.settings and device.overrides merge over it).
# Handshake values follow csap-erp's production setup for the same device family.
DEFAULTS: dict = {
    "options": {
        "Stamp": "{att_stamp}",
        "OpStamp": "{op_stamp}",
        "ErrorDelay": "30",
        "Delay": "30",
        "TransTimes": "00:00;14:05",
        "TransInterval": "1",
        "TransFlag": "1111000000",
        "Realtime": "1",
        "Encrypt": "0",
        "ServerTime": "{server_time}",
    },
    "commands": {
        "check": "CHECK",
        "info": "INFO",
        "reboot": "REBOOT",
        "query_users": "DATA QUERY USERINFO",
        "push_user": (
            "DATA UPDATE USERINFO PIN={pin}\tName={name}\tPri=0\tPasswd=\tCard=\tGrp=1"
            "\tTZ=0000000000000000\tVerify=0"
        ),
        "fetch_logs": "DATA QUERY ATTLOG StartTime={start}\tEndTime={end}",
    },
    "line_ending": "\r\n",
    "upload_reply": "OK",
    "commands_per_poll": 1,
    "command_resend_seconds": 120,
    "command_max_attempts": 3,
    "online_window_seconds": 600,
    "log_heartbeats": False,
}

# What a profile's ``settings`` / a device's ``overrides`` may hold (biometric.md § Ops API).
SETTINGS_RULES: dict = {
    "options": TemplateMapRule(),
    "commands": TemplateMapRule(),
    "line_ending": StrRule(max_len=2, choices=("\r\n", "\n")),
    "upload_reply": StrRule(max_len=16),
    "commands_per_poll": IntRule(1, 20),
    "command_resend_seconds": IntRule(10, 3600),
    "command_max_attempts": IntRule(1, 20),
    "online_window_seconds": IntRule(60, 86400),
    "log_heartbeats": BoolRule(),
}


def validate_settings(obj) -> list[str]:
    """Errors for ``DeviceProfile.settings`` / ``AttendanceDevice.overrides`` (empty = valid)."""
    return validate_settings_against(obj, DEFAULTS, SETTINGS_RULES)


PUNCH_TABLES = {"ATTLOG"}
USER_TABLES = {"OPERLOG", "USERINFO", "USER"}
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def handshake(serial: str, cfg: dict, ctx: dict) -> str:
    eol = cfg.get("line_ending") or "\r\n"
    lines = [f"GET OPTION FROM: {serial}"]
    for key, template in (cfg.get("options") or {}).items():
        if template is None:
            continue
        lines.append(f"{key}={render(str(template), ctx)}")
    return eol.join(lines) + eol


def _int_or_none(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (TypeError, ValueError, AttributeError):
        return None


def parse_attlog(body: str) -> tuple[list[Punch], int]:
    """``PIN⇥YYYY-MM-DD HH:MM:SS⇥status⇥verify⇥workcode…`` per line → (punches, skipped lines)."""
    punches: list[Punch] = []
    skipped = 0
    for line in body.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        pin = parts[0].strip() if parts else ""
        if len(parts) < 2 or not DEVICE_USER_ID_RE.match(pin):
            skipped += 1
            continue
        try:
            local_time = datetime.strptime(parts[1].strip(), _TIME_FORMAT)
        except ValueError:
            skipped += 1
            continue
        punches.append(
            Punch(
                device_user_id=pin,
                local_time=local_time,
                status_code=_int_or_none(parts[2]) if len(parts) > 2 else None,
                verify_code=_int_or_none(parts[3]) if len(parts) > 3 else None,
                work_code=parts[4].strip()[:16] if len(parts) > 4 else "",
                raw=line.strip()[:255],
            )
        )
    return punches, skipped


def is_template_line(line: str) -> bool:
    head = line.lstrip().upper()
    return head.startswith(("FP ", "BIODATA", "FACE ", "USERPIC", "BIOPHOTO")) or "TMP=" in head


def parse_users(body: str) -> list[tuple[str, str]]:
    """``USER PIN=…⇥Name=…`` (OPERLOG) or ``PIN=…⇥Name=…`` (USERINFO) → [(id, name)].

    Fingerprint / face lines are skipped — templates are never stored.
    """
    users: list[tuple[str, str]] = []
    for line in body.splitlines():
        text = line.strip()
        if not text or is_template_line(text):
            continue
        if text.upper().startswith("USER "):
            text = text[5:]
        fields: dict[str, str] = {}
        for part in text.split("\t"):
            key, sep, value = part.partition("=")
            if sep:
                fields[key.strip().upper()] = value.strip()
        pin = fields.get("PIN", "")
        if DEVICE_USER_ID_RE.match(pin):
            users.append((pin, clean_value(fields.get("NAME", ""), max_len=64)))
    return users


def parse_info(raw: str) -> dict:
    """``INFO=`` on getrequest: firmware,users,fingerprints,punches,ip,…"""
    parts = [p.strip() for p in (raw or "").split(",")]
    out: dict = {}
    for idx, key in enumerate(("firmware", "users", "fingerprints", "punches", "ip")):
        if idx < len(parts) and parts[idx]:
            value = parts[idx]
            out[key] = int(value) if key in ("users", "fingerprints", "punches") and value.isdigit() else value
    return out


def render_command(cmd_id: int, kind: str, payload: dict, cfg: dict) -> str:
    template = (cfg.get("commands") or {}).get(kind)
    if not template:
        raise ValueError(f"Command '{kind}' is not set up for this device profile")
    ctx = {key: clean_value(value, max_len=24 if key == "name" else 64) for key, value in (payload or {}).items()}
    return f"C:{cmd_id}:{render(str(template), ctx)}"


def parse_command_results(body: str) -> list[tuple[int, int]]:
    """``ID=<id>&Return=<code>&CMD=…`` per line → [(id, return code)]. Return ≥ 0 = success."""
    results: list[tuple[int, int]] = []
    for line in body.splitlines():
        if not line.strip():
            continue
        params = parse_qs(line.strip())
        cmd_id = _int_or_none((params.get("ID") or [""])[0])
        code = _int_or_none((params.get("Return") or [""])[0])
        if cmd_id is not None:
            results.append((cmd_id, code if code is not None else -1))
    return results
