"""India GST constants + validators — docs/v2/types/shop-profile.md.

Pure functions, no DB access. Used by the shop legal profile, buyer details and
the billing tax engine.
"""
from __future__ import annotations

import re

# GST state / UT codes (first two digits of a GSTIN). Legacy codes 25 (Daman & Diu,
# merged into 26 in 2020) and 28 (undivided Andhra Pradesh) are not offered.
GST_STATES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

DEFAULT_SAC = "996331"  # Restaurant / food-serving services

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
FSSAI_RE = re.compile(r"^\d{14}$")
HSN_SAC_RE = re.compile(r"^\d{4,8}$")
UPI_VPA_RE = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9.\-]{1,63}$")
PINCODE_RE = re.compile(r"^[1-9]\d{5}$")

_GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

COMPOSITION_LEGEND = (
    "Composition taxable person, not eligible to collect tax on supplies"
)


def state_name(code: str | None) -> str:
    return GST_STATES.get((code or "").strip(), "")


def gstin_check_char(first14: str) -> str:
    """Mod-36 check character of a GSTIN (GSTN published algorithm)."""
    total = 0
    for i, ch in enumerate(first14):
        value = _GSTIN_CHARSET.index(ch)
        product = value * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GSTIN_CHARSET[(36 - total % 36) % 36]


def normalize_gstin(value: str | None) -> str:
    return re.sub(r"\s+", "", (value or "")).upper()


def validate_gstin(value: str | None, *, state_code: str | None = None) -> str:
    """Return the normalised GSTIN, or raise ValueError with a staff-readable message.

    Blank is allowed (returns ""). When ``state_code`` is given, the GSTIN's first two
    digits must match it.
    """
    gstin = normalize_gstin(value)
    if not gstin:
        return ""
    if len(gstin) != 15:
        raise ValueError("GSTIN must be 15 characters")
    if not GSTIN_RE.match(gstin):
        raise ValueError("GSTIN format is invalid (e.g. 32ABCDE1234F1Z5)")
    if gstin[:2] not in GST_STATES:
        raise ValueError(f"GSTIN state code {gstin[:2]} is not a valid GST state")
    if gstin_check_char(gstin[:14]) != gstin[14]:
        raise ValueError("GSTIN check digit does not match — please re-check the number")
    if state_code and gstin[:2] != state_code:
        raise ValueError(
            f"GSTIN starts with {gstin[:2]} but the state is {state_code} "
            f"({state_name(state_code) or 'unknown'})"
        )
    return gstin


def validate_state_code(value: str | None) -> str:
    code = (value or "").strip()
    if not code:
        return ""
    if len(code) == 1 and code.isdigit():
        code = f"0{code}"
    if code not in GST_STATES:
        raise ValueError("Unknown GST state code")
    return code


def validate_fssai(value: str | None) -> str:
    fssai = re.sub(r"\s+", "", value or "")
    if not fssai:
        return ""
    if not FSSAI_RE.match(fssai):
        raise ValueError("FSSAI licence number must be exactly 14 digits")
    return fssai


def validate_hsn_sac(value: str | None) -> str:
    code = (value or "").strip()
    if not code:
        return ""
    if not HSN_SAC_RE.match(code):
        raise ValueError("HSN/SAC code must be 4–8 digits")
    return code


def validate_upi_vpa(value: str | None) -> str:
    vpa = (value or "").strip()
    if not vpa:
        return ""
    if not UPI_VPA_RE.match(vpa):
        raise ValueError("UPI ID looks wrong (e.g. shopname@okaxis)")
    return vpa


def validate_pincode(value: str | None) -> str:
    pin = re.sub(r"\s+", "", value or "")
    if not pin:
        return ""
    if not PINCODE_RE.match(pin):
        raise ValueError("PIN code must be 6 digits")
    return pin
