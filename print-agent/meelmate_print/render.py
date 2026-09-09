"""Map PrintJob payload → ESC/POS bytes (58mm)."""
from __future__ import annotations

from typing import Any


def _txt(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _money(value: Any) -> str:
    s = _txt(value) or "0"
    try:
        return f"{float(s):.2f}"
    except ValueError:
        return s


def _line(text: str, width: int = 32) -> bytes:
    return (text[:width] + "\n").encode("ascii", errors="replace")


def _center(text: str) -> bytes:
    return b"\x1b\x61\x01" + _line(text) + b"\x1b\x61\x00"


def _big(text: str) -> bytes:
    return b"\x1d\x21\x11" + _line(text) + b"\x1d\x21\x00"


def render_job(job: dict[str, Any]) -> bytes:
    kind = (job.get("kind") or "").lower()
    payload = job.get("payload") or {}
    if kind == "bill":
        return render_bill(payload)
    if kind == "kot":
        return render_kot(payload)
    return (
        b"\x1b\x40"
        + _line(f"Unknown job kind: {kind}")
        + b"\n\n\n"
        + b"\x1d\x56\x00"
    )


def render_bill(p: dict[str, Any]) -> bytes:
    width = 32
    out = bytearray(b"\x1b\x40")  # init
    out += _center(_txt(p.get("shop_name") or "MeelMate"))
    out += _center(_txt(p.get("shop_code") or ""))
    out += _line("-" * width)
    inv = _txt(p.get("invoice_number"))
    out += _line(f"Bill: {inv}")
    table = _txt(p.get("table_label"))
    order = _txt(p.get("order_number"))
    if table:
        out += _line(f"Table: {table}")
    if order:
        out += _line(f"Order: {order}")
    if p.get("closed_at"):
        out += _line(_txt(p.get("closed_at"))[:19])
    out += _line("-" * width)

    for row in p.get("lines") or []:
        name = _txt(row.get("name"))
        qty = _txt(row.get("quantity"))
        total = _money(row.get("line_total"))
        left = f"{qty} x {name}"
        if len(left) > 20:
            out += _line(left)
            out += _line(total.rjust(width))
        else:
            out += _line(left.ljust(20) + total.rjust(12))

    out += _line("-" * width)
    disc = _money(p.get("discount_amount"))
    if float(disc or 0) > 0:
        out += _line(f"Discount".ljust(20) + f"-{disc}".rjust(12))
    svc = _money(p.get("service_charge_amount"))
    if float(svc or 0) > 0:
        out += _line(f"Service".ljust(20) + svc.rjust(12))
    out += _line(f"Subtotal".ljust(20) + _money(p.get("subtotal")).rjust(12))
    if p.get("tax_split_halves"):
        out += _line(
            f"CGST".ljust(20) + _money(p.get("cgst_amount")).rjust(12)
        )
        out += _line(
            f"SGST".ljust(20) + _money(p.get("sgst_amount")).rjust(12)
        )
    else:
        out += _line(f"Tax".ljust(20) + _money(p.get("tax_amount")).rjust(12))
    out += b"\x1b\x45\x01"  # bold
    out += _line(f"TOTAL".ljust(20) + _money(p.get("total")).rjust(12))
    out += b"\x1b\x45\x00"

    for pay in p.get("payments") or []:
        method = _txt(pay.get("method")).upper()
        out += _line(f"{method}".ljust(20) + _money(pay.get("amount")).rjust(12))

    out += _line("-" * width)
    out += _center(_txt(p.get("footer") or "Thank you"))
    out += b"\n\n\n\n"
    out += b"\x1d\x56\x00"  # full cut
    return bytes(out)


def render_kot(p: dict[str, Any]) -> bytes:
    width = 32
    out = bytearray(b"\x1b\x40")
    out += _big("KOT")
    out += _center(_txt(p.get("table_label") or "Takeaway"))
    out += _line(f"Order: {_txt(p.get('order_number'))}")
    out += _line("-" * width)
    for row in p.get("lines") or []:
        qty = _txt(row.get("quantity"))
        name = _txt(row.get("name"))
        seat = _txt(row.get("seat"))
        note = _txt(row.get("kitchen_note"))
        label = f"{qty} x {name}"
        if seat:
            label += f" [{seat}]"
        out += _line(label)
        if note:
            out += _line(f"  * {note}")
    out += _line("-" * width)
    out += b"\n\n\n\n"
    out += b"\x1d\x56\x00"
    return bytes(out)
