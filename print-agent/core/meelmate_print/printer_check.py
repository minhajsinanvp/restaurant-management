"""Paper sensor + printer check (agent 1.2.6, print-agent.md § Paper low + printer check;
server: print-jobs.md § Paper low + printer check). Pure logic, no I/O; tests cover it.

- ``DLE EOT n`` (0x10 0x04 n) is the ESC/POS real-time status request; the printer answers one
  byte. Every answer has bit 1 and bit 4 set and bits 0 and 7 clear (``& 0x93 == 0x12``), which
  tells a real answer from noise.
  n=1 printer: 0x08 offline. n=2 offline cause: 0x04 cover open, 0x20 stopped by paper end,
  0x40 error. n=4 paper roll sensor: 0x0C near end, 0x60 paper out.
- ``paper_sensor`` (heartbeat meta): near_end | ok | out | no_answer.
- ``capabilities`` (heartbeat meta) from the printer check's sensor answers + the person's
  answers + the connections found.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

DLE_EOT_PRINTER = b"\x10\x04\x01"
DLE_EOT_OFFLINE = b"\x10\x04\x02"
DLE_EOT_PAPER = b"\x10\x04\x04"
DLE_EOT = {1: DLE_EOT_PRINTER, 2: DLE_EOT_OFFLINE, 4: DLE_EOT_PAPER}

SENSOR_STATES = ("near_end", "ok", "out", "no_answer")
CUT_ANSWERS = {"yes": "yes", "no": "no", "no_cutter": "no"}
BUZZER_ANSWERS = {"yes": "yes", "no": "no", "no_buzzer": "no"}  # 1.2.7 beep test
DRAWER_ANSWERS = {"yes": "yes", "no": "no", "no_drawer": "no"}


def valid_status(value: Any) -> bool:
    return isinstance(value, int) and 0 <= value <= 0xFF and (value & 0x93) == 0x12


def first_byte(raw: Any) -> int | None:
    if isinstance(raw, int):
        return raw
    if isinstance(raw, (bytes, bytearray)) and raw:
        return raw[-1]  # the newest byte if more came
    return None


def paper_sensor_state(raw: Any) -> str:
    """DLE EOT 4 answer → near_end | ok | out | no_answer."""
    value = first_byte(raw)
    if not valid_status(value):
        return "no_answer"
    if value & 0x60:
        return "out"
    if value & 0x0C:
        return "near_end"
    return "ok"


def cover_open(raw: Any) -> bool | None:
    """DLE EOT 2 answer → cover open? None = no (valid) answer."""
    value = first_byte(raw)
    if not valid_status(value):
        return None
    return bool(value & 0x04)


def sensor_warning(state: str) -> str:
    return {"out": "Paper out", "near_end": "Paper low"}.get(state, "")


# --- capabilities ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def assemble_capabilities(
    sensors: dict | None,
    answers: dict | None,
    connections: list | None,
    *,
    previous: dict | None = None,
    checked_at: str | None = None,
) -> dict[str, Any]:
    """``sensors`` = ``{"1": byte | None, "2": …, "4": …}`` from step 1 (None = step skipped).
    ``answers`` = ``{"cut": "yes" | "no" | "no_cutter", "paper_mm": 58 | 80, "drawer": "yes" |
    "no" | "no_drawer", "has_paper_low_sensor": bool}``; anything missing = unknown."""
    answers = answers or {}
    previous = previous or {}
    if sensors is None:
        answers_status = bool(previous.get("answers_status"))
        paper_sensor = str(previous.get("paper_sensor") or "unknown")
        cover = previous.get("cover_sensor")
    else:
        bytes_ = {str(k): first_byte(v) for k, v in sensors.items()}
        answered = {k: v for k, v in bytes_.items() if valid_status(v)}
        answers_status = bool(answered)
        if not answered:
            paper_sensor = "none"
        elif paper_sensor_state(bytes_.get("4")) == "near_end" or previous.get("paper_sensor") == "near_end":
            paper_sensor = "near_end"
        else:
            paper_sensor = "out_only" if "4" in answered else "none"
        if "2" not in answered:
            cover = False if answered else None
        else:
            cover = True if cover_open(bytes_["2"]) else previous.get("cover_sensor")
    if answers.get("has_paper_low_sensor") is True:
        paper_sensor = "near_end"
    paper_mm = answers.get("paper_mm")
    try:
        paper_mm = int(paper_mm) if paper_mm is not None else None
    except (TypeError, ValueError):
        paper_mm = None
    clean_connections = []
    for c in connections or []:
        if not isinstance(c, dict):
            continue
        row = {
            "transport": str(c.get("transport") or "")[:16],
            "label": str(c.get("label") or "")[:80],
            "address": str(c.get("address") or "")[:80],
        }
        if row["transport"] and row not in clean_connections:
            clean_connections.append(row)
    return {
        "checked_at": checked_at or now_iso(),
        "answers_status": answers_status,
        "paper_sensor": paper_sensor,
        "cover_sensor": cover,
        "cutter": CUT_ANSWERS.get(str(answers.get("cut") or ""), "unknown"),
        "drawer": DRAWER_ANSWERS.get(str(answers.get("drawer") or ""), "unknown"),
        "buzzer": BUZZER_ANSWERS.get(str(answers.get("buzzer") or ""), previous.get("buzzer") or "unknown"),
        "paper_mm": paper_mm if paper_mm in (58, 80) else None,
        "connections": clean_connections[:10],
    }


def connection_of(entry_or_choice: dict) -> dict[str, str] | None:
    """A printer entry / discovery choice → ``{transport, label, address}``."""
    c = entry_or_choice or {}
    transport = str(c.get("transport") or "").lower()
    if transport == "usb":
        usb = c.get("usb") or {}
        try:
            address = f"{int(usb.get('vendor_id')):04x}:{int(usb.get('product_id')):04x}"
        except (TypeError, ValueError):
            address = ""
        return {"transport": "usb", "label": "USB", "address": address}
    if transport in ("network", "wifi"):
        net = c.get("network") or {}
        address = f"{net.get('host') or ''}:{net.get('port') or 9100}"
        return {"transport": "network", "label": "WiFi / Ethernet", "address": address}
    if transport in ("bluetooth", "bt", "serial"):
        bt = c.get("bluetooth") or {}
        return {"transport": "bluetooth", "label": "Bluetooth", "address": str(bt.get("address") or bt.get("port") or "")}
    if transport in ("windows", "cups"):
        name = (c.get(transport) or {}).get("printer" if transport == "windows" else "queue") or ""
        label = "Windows printer" if transport == "windows" else "Mac printer"
        return {"transport": transport, "label": label, "address": str(name)}
    return None


# --- paper state (heartbeat response ``paper``) → words ------------------------------------


def paper_text(paper: Any) -> tuple[str, str]:
    """``(level, text)``: level "" (nothing to say) | "low" | "out"."""
    if not isinstance(paper, dict) or not paper.get("enabled", True):
        return "", ""
    if paper.get("sensor") == "out":
        return "out", "Paper out"
    if not paper.get("low"):
        return "", ""
    if paper.get("source") == "sensor" or paper.get("sensor") == "near_end":
        return "low", "Paper low · change the roll soon"
    left = paper.get("bills_left")
    if isinstance(left, int) and left >= 0:
        return "low", f"Paper low · about {left} bill{'' if left == 1 else 's'} left"
    return "low", "Paper low"
