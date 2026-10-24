"""What every device driver hands the vendor-neutral core — docs/v2/types/biometric.md."""
from __future__ import annotations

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
