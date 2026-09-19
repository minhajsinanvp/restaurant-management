"""Map PrintJob payload → ESC/POS bytes (58mm Font A ≈ 32 cols)."""
from __future__ import annotations

from typing import Any

# 58mm ESC/POS Font A — keep ≤32 so left/right columns stay aligned
COLS = 32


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


def _line(text: str, width: int = COLS) -> bytes:
    """One normal-size line (truncate to width)."""
    return (text[:width] + "\n").encode("ascii", errors="replace")


def _blank(n: int = 1) -> bytes:
    return b"\n" * n


def _align_left() -> bytes:
    return b"\x1b\x61\x00"


def _align_center() -> bytes:
    return b"\x1b\x61\x01"


def _size_normal() -> bytes:
    return b"\x1d\x21\x00"


def _size_tall() -> bytes:
    """2× height, 1× width — keeps columns parallel on 58mm."""
    return b"\x1d\x21\x01"


def _size_big() -> bytes:
    """2× width and height — use sparingly; always feed after."""
    return b"\x1d\x21\x11"


def _center(text: str) -> bytes:
    return _align_center() + _line(text) + _align_left()


def _header_tall(text: str) -> bytes:
    """Tall centered title with extra feed so the next line does not overlap."""
    return (
        _align_center()
        + _size_tall()
        + _line(text)
        + _size_normal()
        + _blank(1)  # clear second half of double-height cell
        + _align_left()
    )


def _line_spacing(n: int = 22) -> bytes:
    """ESC 3 n — tighter than default (~30) to save paper on 58mm."""
    return bytes([0x1B, 0x33, max(16, min(n, 60))])


def _line_spacing_default() -> bytes:
    return b"\x1b\x32"


def _rule() -> bytes:
    return _line("-" * COLS)


def _row(left: str, right: str, left_width: int = 20) -> bytes:
    """Left + right justified on one line (monospace)."""
    right_width = COLS - left_width
    left = left[:left_width]
    right = right[:right_width]
    if len(left) > left_width - 1 and right:
        # Name too long: wrap name, amount on next line
        return _line(left) + _line(right.rjust(COLS))
    return _line(left.ljust(left_width) + right.rjust(right_width))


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
        + _blank(3)
        + b"\x1d\x56\x00"
    )


def render_bill(p: dict[str, Any]) -> bytes:
    out = bytearray(b"\x1b\x40")  # init
    out += _center(_txt(p.get("shop_name") or "MeelMate"))
    code = _txt(p.get("shop_code") or "")
    if code:
        out += _center(code)
    out += _rule()
    inv = _txt(p.get("invoice_number"))
    if inv:
        out += _line(f"Bill: {inv}")
    table = _txt(p.get("table_label"))
    order = _txt(p.get("order_number"))
    meta_parts = []
    if table:
        meta_parts.append(table)
    if order:
        meta_parts.append(f"#{order}")
    if meta_parts:
        out += _line("  ".join(meta_parts))
    if p.get("closed_at"):
        out += _line(_txt(p.get("closed_at"))[:19])
    out += _rule()

    for row in p.get("lines") or []:
        name = _txt(row.get("name"))
        qty = _txt(row.get("quantity"))
        total = _money(row.get("line_total"))
        out += _row(f"{qty} x {name}", total)

    out += _rule()
    disc = _money(p.get("discount_amount"))
    if float(disc or 0) > 0:
        out += _row("Discount", f"-{disc}")
    svc = _money(p.get("service_charge_amount"))
    if float(svc or 0) > 0:
        out += _row("Service", svc)
    out += _row("Subtotal", _money(p.get("subtotal")))
    if p.get("tax_split_halves"):
        out += _row("CGST", _money(p.get("cgst_amount")))
        out += _row("SGST", _money(p.get("sgst_amount")))
    else:
        out += _row("Tax", _money(p.get("tax_amount")))
    out += b"\x1b\x45\x01"  # bold
    out += _row("TOTAL", _money(p.get("total")))
    out += b"\x1b\x45\x00"

    for pay in p.get("payments") or []:
        method = _txt(pay.get("method")).upper() or "PAY"
        out += _row(method, _money(pay.get("amount")))

    out += _rule()
    out += _center(_txt(p.get("footer") or "Thank you"))
    out += _blank(2)
    out += b"\x1d\x56\x00"  # full cut
    return bytes(out)


def render_kot(p: dict[str, Any]) -> bytes:
    """KOT: Kot No # one line; tall table; item+qty; note on next line only if set."""
    out = bytearray(b"\x1b\x40")
    out += _line_spacing(20)
    out += _align_left()

    order = _txt(p.get("order_number"))
    table = _txt(p.get("table_label") or "Takeaway")
    lines = list(p.get("lines") or [])

    if order:
        out += _line(f"Kot No {order}")
    else:
        out += _line("Kot No")

    out += (
        _align_center()
        + _size_tall()
        + _line(f"Table {table}")
        + _size_normal()
        + _blank(1)
        + _align_left()
    )

    out += _rule()
    out += _row("# Item", "Qty", left_width=26)
    out += _rule()

    total_qty = 0.0
    for i, row in enumerate(lines, 1):
        qty_raw = _txt(row.get("quantity")) or "1"
        try:
            total_qty += float(qty_raw)
        except ValueError:
            total_qty += 1.0
        name = _txt(row.get("name"))
        seat = _txt(row.get("seat"))
        note = _txt(row.get("kitchen_note")).strip()
        if seat:
            name = f"{name} [{seat}]"
        left = f"{i} {name}"
        if len(left) <= 26:
            out += _row(left, qty_raw, left_width=26)
        else:
            out += _row(left[:26], qty_raw, left_width=26)
            rest = left[26:]
            while rest:
                out += _line(("  " + rest)[:COLS])
                rest = rest[COLS - 2 :]
        # Best for kitchen: note on its own line under that item only (skip if empty)
        # Cap length so one order note cannot flood the slip (≈1 thermal line)
        if note:
            note = note[:40]
            out += _line(f"  > {note}")

    out += _rule()
    qty_label = (
        str(int(total_qty))
        if total_qty == int(total_qty)
        else f"{total_qty:g}"
    )
    out += b"\x1b\x45\x01"
    out += _row("Total Qty", qty_label, left_width=26)
    out += b"\x1b\x45\x00"
    out += _line_spacing_default()
    out += _blank(2)
    out += b"\x1d\x56\x00"
    return bytes(out)
