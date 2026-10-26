"""What every device driver hands the vendor-neutral core — docs/v2/types/biometric.md."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

# Staff ID as the device stores it (kept as text: "007" ≠ "7").
DEVICE_USER_ID_RE = re.compile(r"^[A-Za-z0-9]{1,32}$")
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
_UNSAFE_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class Punch:
    device_user_id: str
    local_time: datetime  # naive, device clock (shop time zone)
    status_code: int | None = None
    verify_code: int | None = None
    work_code: str = ""
    raw: str = ""


def render(template: str, ctx: dict) -> str:
    """Fill ``{name}`` placeholders; unknown names stay as written (settings are editable data)."""
    return _PLACEHOLDER_RE.sub(
        lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0), template
    )


def clean_value(value, *, max_len: int = 64) -> str:
    """Command argument from our data: no tab/CR/LF/control chars, so it can't add fields or commands."""
    return _UNSAFE_RE.sub("", str(value if value is not None else "")).strip()[:max_len]


# ---------------------------------------------------------------------------
# Settings validation — biometric.md § Ops API "Settings validation". Every driver module
# exposes ``validate_settings(obj) -> list[str]`` (empty = valid) for ``DeviceProfile.settings``
# and ``AttendanceDevice.overrides``; the generic checks below take the driver's rules.
# ---------------------------------------------------------------------------

SETTINGS_MAX_BYTES = 8 * 1024
TEMPLATE_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
TEMPLATE_MAX_LEN = 300


@dataclass(frozen=True)
class IntRule:
    low: int
    high: int


@dataclass(frozen=True)
class StrRule:
    max_len: int
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class TemplateMapRule:
    """``{key: template}`` object (handshake options, command templates)."""


@dataclass(frozen=True)
class BoolRule:
    pass


def validate_settings_against(obj, defaults: dict, rules: dict) -> list[str]:
    """Errors for a settings / overrides object. Any key may be ``None`` (= remove it)."""
    if not isinstance(obj, dict):
        return ["Must be an object"]
    errors: list[str] = []
    try:
        size = len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError):
        return ["Must be plain JSON"]
    if size > SETTINGS_MAX_BYTES:
        errors.append(f"Too large ({size} bytes, max {SETTINGS_MAX_BYTES})")
    for key, value in obj.items():
        if key not in defaults:
            errors.append(f"{key}: unknown setting (allowed: {', '.join(defaults)})")
            continue
        if value is None:
            continue
        rule = rules.get(key)
        if isinstance(rule, TemplateMapRule):
            errors.extend(_template_map_errors(key, value))
        elif isinstance(rule, IntRule):
            if isinstance(value, bool) or not isinstance(value, int) or not rule.low <= value <= rule.high:
                errors.append(f"{key}: whole number {rule.low}–{rule.high}")
        elif isinstance(rule, StrRule):
            if not isinstance(value, str):
                errors.append(f"{key}: must be text")
            elif rule.choices and value not in rule.choices:
                allowed = " or ".join(json.dumps(c) for c in rule.choices)
                errors.append(f"{key}: must be {allowed}")
            elif len(value) > rule.max_len:
                errors.append(f"{key}: max {rule.max_len} characters")
        elif isinstance(rule, BoolRule):
            if not isinstance(value, bool):
                errors.append(f"{key}: must be true or false")
    return errors


def _template_map_errors(name: str, value) -> list[str]:
    if not isinstance(value, dict):
        return [f"{name}: must be an object of text values"]
    errors: list[str] = []
    for key, template in value.items():
        if not isinstance(key, str) or not TEMPLATE_KEY_RE.match(key):
            errors.append(f"{name}.{key}: key must be a letter then letters, digits or _ (max 32)")
            continue
        if template is None:
            continue
        if not isinstance(template, str):
            errors.append(f"{name}.{key}: must be text or null")
        elif len(template) > TEMPLATE_MAX_LEN:
            errors.append(f"{name}.{key}: max {TEMPLATE_MAX_LEN} characters")
        elif "\r" in template or "\n" in template:
            errors.append(f"{name}.{key}: no line breaks")
    return errors
