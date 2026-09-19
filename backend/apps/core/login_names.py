"""Shop-facing login names (cashier etc.) — not Django USERNAME_FIELD."""
from __future__ import annotations

import re

LOGIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


def normalize_login_name(raw: str) -> str:
    value = (raw or "").strip().lower()
    if "@" in value:
        value = value.split("@", 1)[0]
    value = value.replace(" ", "")
    if not LOGIN_NAME_RE.match(value):
        raise ValueError("Username must be letters, numbers, . _ - (no email required)")
    return value


def login_name_from_email(email: str) -> str:
    return normalize_login_name(email)
