"""Map PrintJob payload -> ESC/POS bytes (or a plain-text preview).

Contracts: docs/v2/types/receipt.md (bill), credit-notes.md (credit note),
day-close.md (Z / X report), print-jobs.md (KOT per station, drawer kick, job kinds),
table-moves.md (table move slip), line-discounts.md (item discounts / complimentary),
takeaway-tokens.md (``TOKEN 23`` on takeaway KOTs, move slips and bills).

Rules:
- Print only server values. Never compute tax or totals here.
- 58 mm paper = 32 columns, 80 mm = 48 columns (Font A). Every printed line fits.
- Older payloads without the GST keys still print (legacy layout per field).
- Text is ASCII only for now. Malayalam / other scripts need raster printing (follow-up).

Layout is built once as a small list of ops (``Doc``) and then written either to
ESC/POS bytes (``to_escpos``) or to a plain-text preview (``to_text``).
"""
from __future__ import annotations

import textwrap
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

COLS_58 = 32
COLS_80 = 48
COLS = COLS_58  # legacy name (58 mm Font A)

# --- ESC/POS commands -------------------------------------------------------
ESC_INIT = b"\x1b\x40"
ESC_BOLD_ON = b"\x1b\x45\x01"
ESC_BOLD_OFF = b"\x1b\x45\x00"
ESC_ALIGN = {"l": b"\x1b\x61\x00", "c": b"\x1b\x61\x01", "r": b"\x1b\x61\x02"}
GS_SIZE = {"n": b"\x1d\x21\x00", "tall": b"\x1d\x21\x01", "big": b"\x1d\x21\x11"}
ESC_SPACING_DEFAULT = b"\x1b\x32"
GS_CUT_FULL = b"\x1d\x56\x00"
GS_CUT_PARTIAL = b"\x1d\x56\x01"
# Blank lines before every cut (receipt.md § Bill looks), so the knife (1-1.5 cm above the
# print head) cuts below the last line: 2 until 1.1.0, 5 (~2 cm) in 1.2.0, 3 (~1.3 cm, half
# of that, user 2026-10-29) since 1.2.1. The printer's "Extra paper before the cut" adds to it.
CUT_FEED = 3
# Per printer (0.10.x): full cut (default), partial cut, or no cutter (tear by hand).
CUT_MODES = ("full", "partial", "none")
ESC_DRAWER = b"\x1b\x70"  # ESC p m t1 t2 — pulse the cash drawer kick-out connector
ESC_BEEP = b"\x1b\x42"  # ESC B n t — buzzer n times, t x 50 ms (1.2.7 KOT buzzer)
GS_RASTER = b"\x1d\x76\x30\x00"  # GS v 0 m=0 — 1-bit raster image (1.2.7 logo)

_TRANSLIT = {
    "—": "-", "–": "-", "‒": "-", "‐": "-", "−": "-",
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "•": "*", "·": "-", "…": "...", " ": " ",
    "₹": "Rs.", "×": "x", "№": "No.",
}


def paper_cols(paper: Any = 58, cols: Any = None) -> int:
    """Columns for the configured paper (58 -> 32, 80 -> 48). ``cols`` overrides."""
    if cols:
        try:
            n = int(cols)
            if 16 <= n <= 64:
                return n
        except (TypeError, ValueError):
            pass
    text = str(paper or "58").lower().replace("mm", "").strip()
    return COLS_80 if text.startswith("8") or text.startswith("7") else COLS_58


# --- value helpers ----------------------------------------------------------

def _txt(value: Any) -> str:
    if value is None:
        return ""
    out = []
    for ch in str(value):
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ch == "\n" or ch == "\t":
            out.append(" ")
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out).strip()


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _money(value: Any) -> str:
    """Display a server money string. Formats only (2 dp); never computes."""
    d = _dec(value)
    if d is None:
        return _txt(value) or "0.00"
    return f"{d.quantize(Decimal('0.01')):f}"


def _whole_money(value: Any) -> str:
    """'180.00' -> '180' (receipt.md § Bill looks: Khamang style item rows); paise stay."""
    text = _money(value)
    return text[:-3] if text.endswith(".00") else text


def _all_whole(lines: list[dict]) -> bool:
    """Every item row's rate and amount is whole rupees (then the rows drop '.00')."""
    for ln in lines:
        for key in ("unit_price", "amount", "line_total"):
            d = _dec(ln.get(key))
            if d is not None and d != d.to_integral_value():
                return False
    return True


def _nonzero(value: Any) -> bool:
    d = _dec(value)
    return d is not None and d != 0


def _qty(value: Any, default: str = "1") -> str:
    """'1.000' -> '1' (display only)."""
    d = _dec(value)
    if d is None:
        return _txt(value) or default
    return f"{d.normalize():f}"


def _rate(value: Any) -> str:
    d = _dec(value)
    if d is None:
        return _txt(value)
    text = f"{d.normalize():f}"
    return text


def _local_dt(iso: Any, tz_name: str = "") -> str:
    """ISO datetime -> '14-10-2026 07:45 PM' in tz (falls back to raw text)."""
    raw = _txt(iso)
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw[:16].replace("T", " ")
    if dt.tzinfo is not None and tz_name:
        try:
            from zoneinfo import ZoneInfo

            dt = dt.astimezone(ZoneInfo(tz_name))
        except Exception:  # tzdata missing (Windows) -> print as sent
            pass
    return dt.strftime("%d-%m-%Y %I:%M %p")


def _local_date(iso: Any) -> str:
    raw = _txt(iso)
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw[:10]).strftime("%d-%m-%Y")
    except ValueError:
        return raw[:10]


def _wrap(text: str, width: int) -> list[str]:
    text = _txt(text)
    if not text:
        return []
    return textwrap.wrap(text, width=max(1, width), break_long_words=True,
                         break_on_hyphens=False) or [""]


def _state(name: Any, code: Any) -> str:
    name, code = _txt(name), _txt(code)
    if name and code:
        return f"{name} ({code})"
    return name or code


# Modifiers (agent 0.5.0, docs/v2/types/modifiers.md): KOT sends names, bills
# [{name, price}]. Older servers send no key -> nothing printed.
KOT_MAX_MODIFIERS = 12
KOT_MODIFIER_MAX_LEN = 40
# Kitchen notes (agent 0.5.0, docs/v2/types/kitchen-notes.md): up to 80 chars, wrapped
# ("Less spicy, No onion · for kid"). Agents < 0.5.0 printed the first 40.
KOT_NOTE_MAX_LEN = 80


def _modifiers(row: dict) -> list[tuple[str, str]]:
    """[(name, price or "")] from a line's ``modifiers`` (strings or {name, price})."""
    raw = row.get("modifiers") if isinstance(row, dict) else None
    if not isinstance(raw, list):
        return []
    out = []
    for m in raw:
        if isinstance(m, dict):
            name, price = _txt(m.get("name")), m.get("price")
        else:
            name, price = _txt(m), None
        if name:
            out.append((name, _money(price) if _nonzero(price) else ""))
    return out


def _plus_rows(label: str, cols: int) -> list[str]:
    """'  + Name' (wrapped, continuation indented under the name)."""
    parts = _wrap(label, cols - 4) or [""]
    return ["  + " + parts[0]] + ["    " + p for p in parts[1:]]


def _note_lines(d: "Doc", row: dict, *, size: str = "n") -> None:
    """'  > Less spicy, No onion - for kid' under the item (max 80 chars); wrapped rows
    continue indented under the note text. Same size as the item line (``big_items``)."""
    raw = row.get("kitchen_note") if isinstance(row, dict) else None
    # Cut the server text (80 chars) before ASCII transliteration ("·" -> "-", "₹" -> "Rs.").
    note = _txt(str(raw)[:KOT_NOTE_MAX_LEN]) if raw not in (None, "") else ""
    if not note:
        return
    parts = _wrap(note, d.cols - 4) or [""]
    for text in ["  > " + parts[0]] + ["    " + p for p in parts[1:]]:
        d.line(text, size=size)


def _modifier_lines(d: "Doc", row: dict, *, prices: bool, size: str = "n",
                    limit: int | None = None, max_len: int | None = None) -> None:
    mods = _modifiers(row)
    if limit:
        mods = mods[:limit]
    for name, price in mods:
        if max_len:
            name = name[:max_len]
        label = f"{name} ({price})" if prices and price else name
        for text in _plus_rows(label, d.cols):
            d.line(text, size=size)


# Item adjustments (agent 0.5.0, docs/v2/types/line-discounts.md): bill lines carry
# ``discount: {type, value, reason, amount} | null``. Older servers send no key.
_LINE_DISCOUNT_KINDS = ("nc", "percent", "fixed")


def _token_text(p: dict) -> str:
    """``TOKEN 23`` for a takeaway token (takeaway-tokens.md, agent 0.5.0), else "".

    The server sends ``token_number`` (int | null) + ``token_label`` ("Token 23" | "").
    An explicit empty ``token_label`` means "do not show" (dine-in, moved to a table)."""
    label = p.get("token_label")
    if label is not None and not _txt(label):
        return ""
    raw = p.get("token_number")
    if raw is not None and not isinstance(raw, bool):
        try:
            number = int(str(raw).strip())
        except (TypeError, ValueError):
            number = 0
        if number >= 1:
            return f"TOKEN {number}"
    return _txt(label).upper() if label else ""


def _contact_text(p: dict) -> str:
    """``Rahul - 98470 12345`` (1.2.9, takeaway-tokens.md § Parcel contact), else "".

    The server sends ``parcel_name`` / ``parcel_phone`` ("" when none; older servers send no
    key). A name the printer can't show (all non-ASCII → "?") is left out."""
    name = _txt(p.get("parcel_name"))
    if name and not name.replace("?", "").strip():
        name = ""
    phone = _txt(p.get("parcel_phone"))
    return " - ".join(part for part in (name, phone) if part)


def _token_block(d: "Doc", p: dict) -> None:
    """Double-size, bold, centred ``TOKEN 23`` (staff call it out; the guest keeps it), then
    the parcel customer's name and phone in bold (1.2.9) so staff can call them."""
    token = _token_text(p)
    if token:
        d.text(token, align="c", bold=True, size="big")
    contact = _contact_text(p)
    if contact:
        d.text(contact, align="c", bold=True)


def _line_discount_row(row: dict) -> tuple[str, str, str] | None:
    """('Complimentary', 'Staff meal', '-250.00') / ('Discount 10%', 'Regular', '-25.00')."""
    disc = row.get("discount") if isinstance(row, dict) else None
    if not isinstance(disc, dict):
        return None
    kind = _txt(disc.get("type")).lower()
    if kind not in _LINE_DISCOUNT_KINDS:
        return None
    if kind == "nc":
        base = "Complimentary"
    elif kind == "percent":
        base = f"Discount {_rate(disc.get('value'))}%"
    else:
        base = "Discount"
    return base, _txt(disc.get("reason")), f"-{_money(disc.get('amount'))}"


def _line_discount_lines(d: "Doc", row: dict) -> None:
    """'  Complimentary (Staff meal)    -250.00' under the item. When that does not fit, the
    kind + amount stay on the row and '(reason)' wraps below it, indented."""
    adj = _line_discount_row(row)
    if not adj:
        return
    base, reason, value = adj
    w, pad = d.cols, "  "
    room = w - len(pad) - len(value) - 1
    full = f"{base} ({reason})" if reason else base
    first, rest = (full, "") if len(full) <= room else (base[:room], f"({reason})" if reason else "")
    d.line((pad + first).ljust(w - len(value)) + value)
    for part in _wrap(rest, w - 4):
        d.line("    " + part)


# --- document model ---------------------------------------------------------

class Doc:
    """Ordered print ops. Every text op is pre-wrapped to fit ``cols``."""

    def __init__(self, cols: int = COLS_58):
        self.cols = cols
        self.ops: list[tuple] = []

    def width(self, size: str = "n") -> int:
        return self.cols // 2 if size == "big" else self.cols

    def text(self, value: Any, align: str = "l", bold: bool = False, size: str = "n") -> None:
        for line in _wrap(_txt(value), self.width(size)):
            self.ops.append(("text", line, align, bold, size))

    def line(self, value: str, bold: bool = False, size: str = "n") -> None:
        """Pre-formatted line (already fits); truncated as a safety net."""
        self.ops.append(("text", value[: self.width(size)], "l", bold, size))

    def row(self, left: Any, right: Any, bold: bool = False, size: str = "n") -> None:
        """Label left, value right. Long labels wrap; value sits on the first line."""
        w = self.width(size)
        left, right = _txt(left), _txt(right)
        if not right:
            self.text(left, bold=bold, size=size)
            return
        if len(right) >= w - 1:
            self.text(left, bold=bold, size=size)
            self.line(right.rjust(w), bold=bold, size=size)
            return
        parts = _wrap(left, w - len(right) - 1) or [""]
        self.line(parts[0].ljust(w - len(right)) + right, bold=bold, size=size)
        for rest in parts[1:]:
            self.line("  " + rest, bold=bold, size=size)

    def segs(self, parts: list[tuple[Any, bool]], align: str = "l", size: str = "n") -> None:
        """One line of (text, bold) parts, e.g. label normal + value bold (agent 1.2.0).
        Pre-formatted (must already fit); cut at the width as a safety net."""
        room, out = self.width(size), []
        for value, bold in parts:
            value = str(value)[:room]  # callers pass _txt() values; padding is kept
            room -= len(value)
            if value:
                out.append((value, bool(bold)))
        self.ops.append(("segs", out, align, size))

    def columns(self, cells: list[tuple[Any, int, str]], bold: bool = False) -> None:
        """Fixed columns: [(text, width, 'l'|'r')]. Widths must sum to cols."""
        out = []
        for value, width, align in cells:
            value = _txt(value)[:width]
            out.append(value.rjust(width) if align == "r" else value.ljust(width))
        self.line("".join(out), bold=bold)

    def rule(self, ch: str = "-") -> None:
        self.ops.append(("text", ch * self.cols, "l", False, "n"))

    def blank(self, n: int = 1) -> None:
        self.ops.append(("feed", n))

    def banner(self, value: str) -> None:
        self.text(value, align="c", bold=True, size="tall")

    def qr(self, data: str, module: int = 5) -> None:
        self.ops.append(("qr", data, module))

    def spacing(self, n: int | None) -> None:
        self.ops.append(("spacing", n))

    def cut(self, feed: int = CUT_FEED) -> None:
        self.blank(feed)
        self.ops.append(("cut",))

    def drawer(self, pin: int = 0, on_ms: int = 100, off_ms: int = 500) -> None:
        """Cash drawer pulse (no paper)."""
        self.ops.append(("drawer", pin, on_ms, off_ms))

    def raster(self, width_bytes: int, height: int, data: bytes) -> None:
        """1-bit raster image (1.2.7 logo), centred. ``data`` = height rows of width_bytes."""
        self.ops.append(("raster", int(width_bytes), int(height), bytes(data)))

    def beep(self, times: int = 3, length: int = 2) -> None:
        """Buzzer (1.2.7 KOT buzzer): ESC B n t. No paper."""
        self.ops.append(("beep", max(1, min(int(times), 9)), max(1, min(int(length), 9))))

    def note(self, value: Any) -> None:
        """Preview-only line (never sent to the printer)."""
        for line in _wrap(_txt(value), self.cols):
            self.ops.append(("note", line))


def escpos_drawer(pin: Any = 0, on_ms: Any = 100, off_ms: Any = 500) -> bytes:
    """ESC p m t1 t2: m 0 = pin 2, 1 = pin 5; t1/t2 in 2 ms units (1..255)."""
    def units(ms: Any, default: int) -> int:
        try:
            value = int(ms)
        except (TypeError, ValueError):
            value = default
        return max(1, min(value // 2, 255))

    m = 1 if str(pin).strip() in ("1", "5") else 0
    return ESC_DRAWER + bytes([m, units(on_ms, 100), units(off_ms, 500)])


def escpos_qr(data: str, module: int = 5, ecc: str = "M") -> bytes:
    """Native QR (GS ( k): model 2, module size, error level, store, print."""
    payload = data.encode("ascii", errors="replace")
    ecc_byte = {"L": 48, "M": 49, "Q": 50, "H": 51}.get(ecc, 49)
    n = len(payload) + 3
    pl, ph = n & 0xFF, (n >> 8) & 0xFF
    module = max(1, min(int(module), 16))
    return (
        b"\x1d\x28\x6b\x04\x00\x31\x41\x32\x00"  # fn 165: model 2
        + b"\x1d\x28\x6b\x03\x00\x31\x43" + bytes([module])  # fn 167: module size
        + b"\x1d\x28\x6b\x03\x00\x31\x45" + bytes([ecc_byte])  # fn 169: error level
        + b"\x1d\x28\x6b" + bytes([pl, ph]) + b"\x31\x50\x30" + payload  # fn 180: store
        + b"\x1d\x28\x6b\x03\x00\x31\x51\x30"  # fn 181: print
    )


def to_escpos(doc: Doc, cut: str = "full", feed_before_cut: int = 0) -> bytes:
    """``cut``: full (``GS V 0``) | partial (``GS V 1``) | none (feed only).
    ``feed_before_cut``: extra blank lines before each cut, for printers that cut through the
    last line. The defaults give exactly the bytes of every agent before 0.10.x."""
    cut_bytes = {"partial": GS_CUT_PARTIAL, "none": b""}.get(cut, GS_CUT_FULL)
    extra_feed = b"\n" * max(0, min(int(feed_before_cut or 0), 8))
    out = bytearray(ESC_INIT)
    spacing: int | None = None
    for op in doc.ops:
        kind = op[0]
        if kind == "text":
            _, line, align, bold, size = op
            if size != "n" and spacing is not None:
                out += ESC_SPACING_DEFAULT  # tight spacing would clip double height
            out += ESC_ALIGN[align]
            if bold:
                out += ESC_BOLD_ON
            if size != "n":
                out += GS_SIZE[size]
            out += line.encode("ascii", errors="replace") + b"\n"
            if size != "n":
                out += GS_SIZE["n"]
                if spacing is not None:
                    out += bytes([0x1B, 0x33, spacing])
            if bold:
                out += ESC_BOLD_OFF
            if align != "l":
                out += ESC_ALIGN["l"]
        elif kind == "segs":
            _, parts, align, size = op
            if size != "n" and spacing is not None:
                out += ESC_SPACING_DEFAULT
            out += ESC_ALIGN[align]
            if size != "n":
                out += GS_SIZE[size]
            for value, bold in parts:
                encoded = value.encode("ascii", errors="replace")
                out += (ESC_BOLD_ON + encoded + ESC_BOLD_OFF) if bold else encoded
            out += b"\n"
            if size != "n":
                out += GS_SIZE["n"]
                if spacing is not None:
                    out += bytes([0x1B, 0x33, spacing])
            if align != "l":
                out += ESC_ALIGN["l"]
        elif kind == "feed":
            out += b"\n" * op[1]
        elif kind == "qr":
            out += ESC_ALIGN["c"] + escpos_qr(op[1], op[2]) + b"\n" + ESC_ALIGN["l"]
        elif kind == "spacing":
            spacing = None if op[1] is None else max(16, min(int(op[1]), 60))
            out += ESC_SPACING_DEFAULT if spacing is None else bytes([0x1B, 0x33, spacing])
        elif kind == "cut":
            out += extra_feed + cut_bytes
        elif kind == "drawer":
            out += escpos_drawer(op[1], op[2], op[3])
        elif kind == "raster":
            _, wb, h, data = op
            out += (ESC_ALIGN["c"] + GS_RASTER + bytes([wb & 0xFF, wb >> 8, h & 0xFF, h >> 8])
                    + data + ESC_ALIGN["l"])
        elif kind == "beep":
            out += ESC_BEEP + bytes([op[1], op[2]])
    return bytes(out)


def to_text(doc: Doc) -> str:
    """Plain-text preview: same wrapping/columns as paper. Tall/big lines are marked."""
    lines: list[str] = []
    for op in doc.ops:
        kind = op[0]
        if kind == "segs":
            op = ("text", "".join(v for v, _ in op[1]), op[2], False, op[3])
            kind = "text"
        if kind == "text":
            _, line, align, _bold, size = op
            w = doc.width(size)
            if size == "big":
                line = " ".join(line)  # double width: each char takes two cells
                w = doc.cols
            if align == "c":
                line = line.center(w).rstrip()
            elif align == "r":
                line = line.rjust(w)
            lines.append(line.rstrip())
        elif kind == "feed":
            lines.extend([""] * op[1])
        elif kind == "qr":
            box = doc.cols // 2
            lines.append(("+" + "-" * (box - 2) + "+").center(doc.cols).rstrip())
            lines.append(("|" + "UPI QR".center(box - 2) + "|").center(doc.cols).rstrip())
            lines.append(("+" + "-" * (box - 2) + "+").center(doc.cols).rstrip())
        elif kind == "cut":
            lines.append("~" * doc.cols)
        elif kind == "drawer":
            pin = "5" if str(op[1]) in ("1", "5") else "2"
            lines.append(f"[OPEN DRAWER pin {pin} {op[2]}/{op[3]}ms]"[: doc.cols])
        elif kind == "note":
            lines.append(op[1])
        elif kind == "raster":
            lines.append("[LOGO]".center(doc.cols).rstrip())
        elif kind == "beep":
            lines.append(f"[BEEP x{op[1]}]"[: doc.cols])
    return "\n".join(lines) + "\n"


# --- shared blocks ----------------------------------------------------------

def _supplier_block(d: Doc, supplier: dict, shop_name: str = "", compact: bool = False,
                    big_name: bool = False) -> None:
    """``big_name``: Khamang style, the trade name double size in capitals."""
    trade = _txt(supplier.get("trade_name")) or _txt(shop_name)
    legal = _txt(supplier.get("legal_name"))
    if trade and big_name:
        d.text(trade.upper(), align="c", bold=True, size="big")
    elif trade:
        d.text(trade, align="c", bold=True, size="tall")
    if legal and legal.lower() != trade.lower():
        d.text(legal, align="c")
    branch = _txt(supplier.get("branch_name"))
    if branch and branch.lower() not in (trade.lower(), legal.lower()):
        d.text(branch, align="c")
    addr = supplier.get("address_lines")
    if isinstance(addr, list):
        for a in addr:
            d.text(a, align="c")
    elif supplier.get("address"):
        d.text(supplier.get("address"), align="c")
    state = _txt(supplier.get("state_name"))
    code = _txt(supplier.get("state_code"))
    if (state or code) and not compact:  # compact: the GSTIN already starts with the code
        d.text(f"State: {state}" + (f", Code: {code}" if code else ""), align="c")
    if supplier.get("phone"):
        d.text(f"Ph: {_txt(supplier.get('phone'))}", align="c")
    if supplier.get("gstin"):
        d.text(f"GSTIN: {_txt(supplier.get('gstin'))}", align="c", bold=True)
    if compact and supplier.get("fssai_license"):
        d.text(f"FSSAI: {_txt(supplier.get('fssai_license'))}", align="c")


def _buyer_block(d: Doc, buyer: Any, pos_text: str = "") -> None:
    if not isinstance(buyer, dict) or not any(
        buyer.get(k) for k in ("name", "gstin", "address", "phone")
    ):
        return
    d.text("Bill to:", bold=True)
    if buyer.get("name"):
        d.text(buyer["name"])
    if buyer.get("gstin"):
        d.text(f"GSTIN: {_txt(buyer['gstin'])}")
    if buyer.get("address"):
        d.text(buyer["address"])
    if buyer.get("phone"):
        d.text(f"Ph: {_txt(buyer['phone'])}")
    if pos_text:
        d.text(f"State: {pos_text}")


def _tax_cols(d: Doc) -> list[int]:
    # Tax | Rate | Taxable | Amount
    return [5, 6, 10, 11] if d.cols < 40 else [8, 8, 16, 16]


def _tax_header(d: Doc) -> None:
    w = _tax_cols(d)
    d.columns([("Tax", w[0], "l"), ("Rate", w[1], "r"), ("Taxable", w[2], "r"),
               ("Amount", w[3], "r")], bold=True)


def _tax_row(d: Doc, tax: str, rate: Any, taxable: Any, amount: Any) -> None:
    w = _tax_cols(d)
    rate_s = f"{_rate(rate)}%" if _txt(rate) != "" else ""
    d.columns([(tax, w[0], "l"), (rate_s, w[1], "r"), (_money(taxable), w[2], "r"),
               (_money(amount), w[3], "r")])


# --- BILL -------------------------------------------------------------------

def _item_lines(d: Doc, lines: list[dict], compact: bool = False, sac: bool = True,
                heading_rule: bool = False, upper: bool = False, whole: bool = False) -> None:
    """Agent 1.2.3 (receipt.md § Bill looks): every bill has the heading row and the quantity
    on the item's own row. ``Item | Qty | Rate | Amount`` on both papers (58 mm had no Rate
    before 1.2.5): 80 mm fixed columns; 58 mm columns fit the widest value and the name gets
    the rest (about 13 letters; a longer name goes on to the next line).

    ``compact`` (receipt.md § Compact bill): no rule under the heading. ``sac`` False drops SAC
    codes (a B2C compact bill: not needed below Rs. 5 crore turnover). Khamang style:
    ``heading_rule`` a rule under the heading, ``upper`` item names in capitals, ``whole``
    rates and amounts without '.00' (the caller checks that every row is whole rupees)."""
    fmt = _whole_money if whole else _money
    sacs = [_txt(ln.get("hsn_sac_code")) for ln in lines] if sac else []
    uniform_sac = sacs[0] if sacs and sacs[0] and len(set(sacs)) == 1 else ""
    rates = [ln.get("tax_rate") for ln in lines if ln.get("tax_rate") not in (None, "")]
    uniform_rate = len({_rate(r) for r in rates}) <= 1 and len(rates) in (0, len(lines))
    if uniform_sac:
        d.text(f"SAC {uniform_sac} (all items)")
    wide = d.cols >= 40

    rows = []
    for ln in lines:
        name = _txt(ln.get("name")) or "Item"
        rate = ln.get("unit_price")
        amount = fmt(ln.get("amount") if "amount" in ln else ln.get("line_total"))
        rows.append((ln, name.upper() if upper else name, _qty(ln.get("quantity")),
                     fmt(rate) if rate is not None else "", amount))
    if wide:
        d.columns([("Item", 22, "l"), ("Qty", 5, "r"), ("Rate", 10, "r"), ("Amount", 11, "r")],
                  bold=True)
    else:
        # Right-aligned Qty / Rate / Amount just wider than their widest value: one space before
        # the qty, two before the rate ("1  310.00", never read as 1310.00), one before the
        # amount; the name fills the rest of the row (1.2.5: Rate on 58 mm too).
        qty_w = max([len("Qty")] + [len(r[2]) for r in rows]) + 1
        rate_w = max([len("Rate")] + [len(r[3]) for r in rows]) + 2
        amt_w = max([len("Amount")] + [len(r[4]) for r in rows]) + 1
        name_w = d.cols - qty_w - rate_w - amt_w
        d.columns([("Item", name_w, "l"), ("Qty", qty_w, "r"), ("Rate", rate_w, "r"),
                   ("Amount", amt_w, "r")], bold=True)
    if heading_rule or not compact:
        d.rule()

    for ln, name, qty, rate, amount in rows:
        extras = []
        code = _txt(ln.get("hsn_sac_code")) if sac else ""
        if code and not uniform_sac:
            extras.append(f"SAC {code}")
        if not uniform_rate and ln.get("tax_rate") not in (None, ""):
            extras.append(f"GST {_rate(ln.get('tax_rate'))}%")
        extra = "  ".join(extras)

        if wide:
            parts = _wrap(name, 21) or [name]
            d.columns([(parts[0], 22, "l"), (qty, 5, "r"), (rate, 10, "r"), (amount, 11, "r")])
        else:
            parts = _wrap(name, name_w) or [name]
            # The rest of a long name has its own line(s): use the paper's width, not the column.
            parts = parts[:1] + _wrap(" ".join(parts[1:]), d.cols - 2)
            d.columns([(parts[0], name_w, "l"), (qty, qty_w, "r"), (rate, rate_w, "r"),
                       (amount, amt_w, "r")])
        for rest in parts[1:]:
            d.line("  " + rest)
        _modifier_lines(d, ln, prices=True)  # already inside the rate (never re-added)
        if extra:
            d.line("  " + extra)
        _line_discount_lines(d, ln)  # 0.5.0: '  Complimentary (reason)   -250.00'


def _bill_tax_section(d: Doc, p: dict) -> None:
    summary = p.get("tax_summary")
    if not isinstance(summary, list):
        # legacy payload (before per-rate GST)
        if p.get("tax_split_halves"):
            d.row(f"CGST {_rate(p.get('cgst_rate_percent'))}%".replace(" %", ""),
                  _money(p.get("cgst_amount")))
            d.row(f"SGST {_rate(p.get('sgst_rate_percent'))}%".replace(" %", ""),
                  _money(p.get("sgst_amount")))
        elif _nonzero(p.get("tax_amount")):
            d.row("Tax", _money(p.get("tax_amount")))
        return
    if not summary:
        return  # Bill of Supply: no tax
    d.rule()
    _tax_header(d)
    for row in summary:
        if _nonzero(row.get("igst_amount")) or (p.get("inter_state") and not _nonzero(row.get("cgst_amount"))):
            _tax_row(d, "IGST", row.get("igst_rate") or row.get("rate"),
                     row.get("taxable_value"), row.get("igst_amount"))
        else:
            _tax_row(d, "CGST", row.get("cgst_rate"), row.get("taxable_value"), row.get("cgst_amount"))
            _tax_row(d, "SGST", row.get("sgst_rate"), row.get("taxable_value"), row.get("sgst_amount"))
    d.rule()
    d.row("Total GST", _money(p.get("tax_amount")), bold=True)


def _compact_tax_rows(d: Doc, p: dict, row: Any = None) -> None:
    """'CGST 2.5%   18.69' per rate, no table, no Total GST (receipt.md § Compact bill).
    Several rates name each rate's taxable value: 'CGST 9% on 21.18   1.91'.
    ``row``: how a label + value prints (Khamang style pushes them right)."""
    put = row or d.row
    summary = p.get("tax_summary")
    if not isinstance(summary, list):
        _bill_tax_section(d, p)
        return
    on = len(summary) > 1
    for r in summary:
        tail = f" on {_money(r.get('taxable_value'))}" if on else ""
        if _nonzero(r.get("igst_amount")) or (p.get("inter_state") and not _nonzero(r.get("cgst_amount"))):
            put(f"IGST {_rate(r.get('igst_rate') or r.get('rate'))}%{tail}",
                _money(r.get("igst_amount")))
        else:
            put(f"CGST {_rate(r.get('cgst_rate'))}%{tail}", _money(r.get("cgst_amount")))
            put(f"SGST {_rate(r.get('sgst_rate'))}%{tail}", _money(r.get("sgst_amount")))


def _bill_banners(d: Doc, p: dict, copy_label: str = "") -> None:
    """VOID / DUPLICATE / COMPLIMENTARY banners and the copy label, above the shop name."""
    status = _txt(p.get("status")).lower()
    if status == "void":
        d.banner("*** VOID ***")
        d.text("Cancelled - not valid for payment", align="c")
    if p.get("is_duplicate"):
        d.banner("** DUPLICATE **")
        n = p.get("reprint_count")
        if n:
            d.text(f"Reprint {n}", align="c")
    if p.get("is_no_charge"):  # 0.5.0: whole bill on the house (line-discounts.md)
        d.banner("COMPLIMENTARY - NO CHARGE")
    if copy_label:  # 0.7.0: several copies of one bill (see bill_copy_label)
        d.text(copy_label, align="c", bold=True)
    if status == "void" or p.get("is_duplicate") or p.get("is_no_charge") or copy_label:
        d.blank()


def _number_label(p: dict) -> str:
    """'Bill No' under a BILL heading (every bill since 2026-10-29, receipt.md § Bill looks);
    older payloads keep 'Invoice No' on a tax invoice."""
    if _txt(p.get("document_title")).upper() == "BILL":
        return "Bill No"
    doc_type = p.get("document_type")
    return "Bill No" if doc_type == "bill_of_supply" else ("Invoice No" if doc_type else "Bill")


def _bill_money_rows(d: Doc, p: dict, compact: bool, row: Any = None) -> None:
    """Subtotal .. Round off, server values only. ``row(label, value)`` prints each one
    (Khamang style pushes them right)."""
    put = row or d.row
    sc = p.get("service_charge")
    adjusted = any(_nonzero(p.get(k)) for k in (
        "line_discount_amount", "no_charge_amount", "discount_amount", "packing_charge_amount"
    )) or (
        bool(sc.get("applied")) and _nonzero(sc.get("amount")) if isinstance(sc, dict)
        else _nonzero(p.get("service_charge_amount"))
    )
    if not compact or adjusted:  # compact: no adjustment → Subtotal is the grand total
        put("Subtotal", _money(p.get("subtotal")))
    # 0.5.0: item adjustments come off before the bill discount (line-discounts.md)
    if _nonzero(p.get("line_discount_amount")):
        put("Item discounts", f"-{_money(p.get('line_discount_amount'))}")
    if _nonzero(p.get("no_charge_amount")):
        put("Complimentary", f"-{_money(p.get('no_charge_amount'))}")
    if _nonzero(p.get("discount_amount")):
        reason = _txt(p.get("discount_reason"))
        put(f"Discount ({reason})" if reason else "Discount", f"-{_money(p.get('discount_amount'))}")
    if isinstance(sc, dict):
        if sc.get("applied") and _nonzero(sc.get("amount")):
            put(sc.get("label") or "Service charge (voluntary)", _money(sc.get("amount")))
    elif _nonzero(p.get("service_charge_amount")):
        put("Service charge (voluntary)", _money(p.get("service_charge_amount")))
    # 0.5.0: parcel packing (packing-charge.md), already inside the taxable value
    if _nonzero(p.get("packing_charge_amount")):
        put("Packing charge", _money(p.get("packing_charge_amount")))
    taxed = isinstance(p.get("tax_summary"), list) and bool(p.get("tax_summary"))
    if (p.get("taxable_value") is not None and p.get("document_type") != "bill_of_supply"
            and (taxed or not compact)):
        put("Taxable value", _money(p.get("taxable_value")))
    if compact:
        _compact_tax_rows(d, p, row=put)
    else:
        _bill_tax_section(d, p)
    if _nonzero(p.get("round_off")):
        ro = _dec(p.get("round_off"))
        put("Round off", ("+" if ro and ro > 0 else "") + _money(p.get("round_off")))


def _grand_total(d: Doc, value: str, label: str = "BILL AMOUNT") -> None:
    """Double width + height (agent 1.2.0): double height alone looked squeezed. When label and
    amount don't fit half the columns (58 mm), the label prints on its own line (double size
    too since 1.2.3, when it fits) and the amount double size under it, right-aligned.
    Both looks say BILL AMOUNT since 1.2.3 (Classic said GRAND TOTAL)."""
    half = d.width("big")
    if len(label) + 1 + len(value) <= half:
        d.row(label, value, bold=True, size="big")
    else:
        d.text(label, bold=True, size="big" if len(label) <= half else "n")
        d.line(value.rjust(half), bold=True, size="big")


def _brand_line(d: Doc, p: dict) -> None:
    """receipt.md § Bill looks: 'Billing software: MeelMate' as the bill's last line, when
    the shop has it on (the server sends "" when superadmin switched it off)."""
    brand = _txt(p.get("brand_line"))
    if brand:
        d.blank()
        d.text(brand, align="c")


def build_bill(p: dict, cols: int = COLS_58, qr: bool = True, copy_label: str = "") -> Doc:
    """Full layout, or the compact one when ``layout == "compact"`` (agent 0.9.0, receipt.md
    § Compact bill: every bill). Compact keeps the legal lines only: no State line, table
    (unless ``at_table``), place of supply (unless sent), SAC (unless a buyer GSTIN), Subtotal
    (unless an adjustment), tax table, Total GST, words, reverse charge or rules around payments.

    Agent 1.2.0 (receipt.md § Bill looks): this is the Classic look. The total prints double
    width + height (labelled BILL AMOUNT since 1.2.3), a ``BILL`` heading numbers the bill
    ``Bill No``, ``brand_line`` ends it, and ``bill_look == "khamang"`` hands the payload to
    ``build_bill_khamang``. 1.2.3: ``waiter_name`` prints 'Waiter: Ravi' when the server sends it."""
    if _txt(p.get("bill_look")).lower() == "khamang":
        return build_bill_khamang(p, cols=cols, qr=qr, copy_label=copy_label)
    compact = _txt(p.get("layout")).lower() == "compact"
    d = Doc(cols)
    _bill_banners(d, p, copy_label)

    supplier = p.get("supplier")
    if isinstance(supplier, dict) and supplier:
        _supplier_block(d, supplier, p.get("shop_name") or "", compact=compact)
    else:
        d.text(p.get("shop_name") or "MeelMate", align="c", bold=True)
        if p.get("shop_code"):
            d.text(p.get("shop_code"), align="c")
    d.rule()

    title = _txt(p.get("document_title"))
    if title:
        d.text(title, align="c", bold=True)
    _token_block(d, p)  # 0.5.0: takeaway token, the guest keeps the bill to collect

    number = _txt(p.get("invoice_number"))
    provisional = bool(p.get("is_provisional")) or number.upper().startswith("OPEN-")
    if number and not provisional:
        d.row(f"{_number_label(p)}:", number)
    when = _txt(p.get("issued_at_local")) or _local_dt(p.get("closed_at"), _txt(p.get("timezone")))
    table = _txt(p.get("table_label"))
    order = _txt(p.get("order_number"))
    if compact and p.get("at_table") and table:
        # Table bill: the waiter matches the slip to its table; the date shares the row when
        # both fit, else the table gets its own line.
        label = f"Table: {table}"
        if len(_txt(label)) + 1 + len(when) <= d.cols:
            d.row(label, when)
        else:
            d.text(label)
            if when:
                d.row("Date:", when)
    elif compact and (not number or provisional):
        # Pre-bill: no bill number yet, so the order number shares the date row.
        if when or order:
            d.row(when, order)
    elif compact:
        if when:
            d.row("Date:", when)
    else:
        if when:
            d.row("Date:", when)
        if table or order:
            d.row(f"Table: {table}" if table else "", f"Order #{order}" if order else "")
    waiter = _txt(p.get("waiter_name"))  # 1.2.3: "" unless the shop's switch is on
    if waiter:
        d.text(f"Waiter: {waiter}")
    pos = p.get("place_of_supply")
    pos_text = _state(pos.get("state_name"), pos.get("state_code")) if isinstance(pos, dict) else ""
    if pos_text:
        d.text(f"Place of supply: {pos_text}")
    buyer = p.get("buyer")
    if isinstance(buyer, dict) and any(buyer.get(k) for k in ("name", "gstin", "address", "phone")):
        d.rule()
        _buyer_block(d, buyer)
    d.rule()

    lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
    # Compact B2C bills drop SAC; a buyer with a GSTIN (B2B) still gets it.
    buyer_gstin = isinstance(buyer, dict) and bool(_txt(buyer.get("gstin")))
    _item_lines(d, lines, compact=compact, sac=not compact or buyer_gstin)
    d.rule()

    _bill_money_rows(d, p, compact)
    _grand_total(d, _money(p.get("grand_total") or p.get("total")))
    words = _txt(p.get("amount_in_words"))
    if words and not compact:
        d.text(words)

    payments = [x for x in (p.get("payments") or []) if isinstance(x, dict)]
    if payments:
        if not compact:
            d.rule()
        for pay in payments:
            d.row(f"Paid - {_txt(pay.get('method')).upper() or 'PAY'}", _money(pay.get("amount")))
            if pay.get("reference"):
                d.line(f"  Ref: {_txt(pay.get('reference'))}")
    # Compact: an unpaid pre-bill's balance is the grand total, so only a part payment shows it.
    if _nonzero(p.get("amount_due")) and (payments or not compact):
        if payments and p.get("amount_paid") is not None:
            d.row("Amount paid", _money(p.get("amount_paid")))
        d.row("Balance due", _money(p.get("amount_due")), bold=True)

    upi = p.get("upi_qr")
    if isinstance(upi, dict) and upi.get("uri"):
        d.rule()
        d.text("Scan to pay" if compact else "Scan to pay with any UPI app", align="c", bold=True)
        if qr:
            d.qr(str(upi["uri"]), module=5 if cols < 40 else 6)
        d.text(f"UPI ID: {_txt(upi.get('vpa'))}", align="c")
        if not compact:
            if upi.get("amount"):
                d.text(f"Amount: {_money(upi.get('amount'))}", align="c")
            d.text("No QR? Pay to the UPI ID above.", align="c")

    legal = []
    if p.get("legend"):
        legal.append(("text", p.get("legend")))
    if "reverse_charge" in p and not compact:
        legal.append(("text", f"Reverse charge: {'Yes' if p.get('reverse_charge') else 'No'}"))
    fssai_in_header = compact and isinstance(supplier, dict) and bool(supplier.get("fssai_license"))
    if p.get("fssai_line") and not fssai_in_header:
        legal.append(("text", p.get("fssai_line")))
    if legal:
        d.rule()
        for _, value in legal:
            d.text(value, align="c")
    if compact:
        footer = _txt(p.get("footer"))  # only the shop's own message (receipt.md)
        if footer:
            d.rule()
            d.text(footer, align="c")
    else:
        d.rule()
        d.text(p.get("footer") or "Thank you", align="c")
    _brand_line(d, p)
    d.cut()
    return d

KHAMANG_THANKS = "Thank You, Visit Again!"
_DETAIL_LABEL = 10  # 'BILL NO   ', 'ORDER NO  ', 'DATE      '


def _right_row(d: Doc, label: Any, value: Any, bold: bool = False) -> None:
    """Khamang style totals: the label ends at column 34 of 48 (22 of 32), the value is
    right-aligned. Too long for that → an ordinary left / right row."""
    split = d.cols * 34 // 48
    label, value = _txt(label), _txt(value)
    if len(label) > split or len(value) > d.cols - split:
        d.row(label, value, bold=bold)
        return
    d.line(label.rjust(split) + value.rjust(d.cols - split), bold=bold)


def _detail_row(d: Doc, label: str, value: str, right: tuple[str, str] | None = None) -> None:
    """'BILL NO   2627-0081': label normal, value bold. ``right`` ('TABLE', 'T2') shares the
    line from 5/8 of the width when it fits, else gets its own line."""
    value = _txt(value)
    left = [(label.ljust(_DETAIL_LABEL), False), (value, True)]
    if not right:
        d.segs(left)
        return
    r_label, r_value = right[0], _txt(right[1])
    used = _DETAIL_LABEL + len(value)
    start = max(used + 2, d.cols * 5 // 8)
    if start + len(r_label) + 2 + len(r_value) <= d.cols:
        d.segs(left + [(" " * (start - used) + r_label + "  ", False), (r_value, True)])
        return
    d.segs(left)
    d.segs([(r_label.ljust(_DETAIL_LABEL), False), (r_value, True)])


def build_bill_khamang(p: dict, cols: int = COLS_58, qr: bool = True, copy_label: str = "") -> Doc:
    """Khamang style (agent 1.2.0, receipt.md § Bill looks; the shop's superadmin picks it).
    Same values as the Classic compact bill, laid out like the Kolhapur bill the user chose:
    big name and BILL, a label / value details block (with WAITER when the server sends
    ``waiter_name``, 1.2.3), CAPITAL item names (whole rupees without .00), totals pushed right,
    a double-size BILL AMOUNT and a thank-you line."""
    d = Doc(cols)
    _bill_banners(d, p, copy_label)
    supplier = p.get("supplier")
    if isinstance(supplier, dict) and supplier:
        _supplier_block(d, supplier, p.get("shop_name") or "", compact=True, big_name=True)
    else:
        d.text(_txt(p.get("shop_name") or "MeelMate").upper(), align="c", bold=True, size="big")
    d.rule()
    d.text(_txt(p.get("document_title")) or "BILL", align="c", bold=True, size="big")
    _token_block(d, p)
    d.rule()

    number = _txt(p.get("invoice_number"))
    provisional = bool(p.get("is_provisional")) or number.upper().startswith("OPEN-")
    order = _txt(p.get("order_number"))
    table = _txt(p.get("table_label")) if p.get("at_table") else ""
    first = ("BILL NO", number) if number and not provisional else (
        ("ORDER NO", order) if order else None)
    right = ("TABLE", table) if table else None
    if first:
        _detail_row(d, *first, right=right)
    elif right:
        _detail_row(d, *right)
    waiter = _txt(p.get("waiter_name"))  # 1.2.3: "" unless the shop's switch is on
    if waiter:
        _detail_row(d, "WAITER", waiter)
    when = _txt(p.get("issued_at_local")) or _local_dt(p.get("closed_at"), _txt(p.get("timezone")))
    if when:
        _detail_row(d, "DATE", when)
    pos = p.get("place_of_supply")
    pos_text = _state(pos.get("state_name"), pos.get("state_code")) if isinstance(pos, dict) else ""
    if pos_text:
        d.text(f"Place of supply: {pos_text}")
    buyer = p.get("buyer")
    if isinstance(buyer, dict) and any(buyer.get(k) for k in ("name", "gstin", "address", "phone")):
        d.rule()
        _buyer_block(d, buyer)
    d.rule("=")

    lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
    buyer_gstin = isinstance(buyer, dict) and bool(_txt(buyer.get("gstin")))
    _item_lines(d, lines, compact=True, sac=buyer_gstin, heading_rule=True, upper=True,
                whole=_all_whole(lines))
    d.rule()

    _bill_money_rows(d, p, compact=True, row=lambda label, value: _right_row(d, label, value))
    d.blank()
    _grand_total(d, _money(p.get("grand_total") or p.get("total")))

    payments = [x for x in (p.get("payments") or []) if isinstance(x, dict)]
    if payments:
        d.blank()
    for pay in payments:
        _right_row(d, f"Paid by {_txt(pay.get('method')).upper() or 'PAY'}", _money(pay.get("amount")))
        if pay.get("reference"):
            d.text(f"Ref: {_txt(pay.get('reference'))}", align="r")
    if _nonzero(p.get("amount_due")) and payments:
        if p.get("amount_paid") is not None:
            _right_row(d, "Amount paid", _money(p.get("amount_paid")))
        _right_row(d, "Balance due", _money(p.get("amount_due")), bold=True)

    upi = p.get("upi_qr")
    if isinstance(upi, dict) and upi.get("uri"):
        d.rule()
        d.text("Scan to pay", align="c", bold=True)
        if qr:
            d.qr(str(upi["uri"]), module=5 if cols < 40 else 6)
        d.text(f"UPI ID: {_txt(upi.get('vpa'))}", align="c")
    fssai_in_header = isinstance(supplier, dict) and bool(supplier.get("fssai_license"))
    legal = [x for x in (p.get("legend"), None if fssai_in_header else p.get("fssai_line")) if x]
    if legal:
        d.rule()
        for value in legal:
            d.text(value, align="c")
    d.rule()
    d.text(_txt(p.get("footer")) or KHAMANG_THANKS, align="c", bold=True)
    _brand_line(d, p)
    d.cut()
    return d


# --- CREDIT NOTE ------------------------------------------------------------

def build_credit_note(p: dict, cols: int = COLS_58, qr: bool = True) -> Doc:
    d = Doc(cols)
    if p.get("is_duplicate"):
        d.banner("** DUPLICATE **")
        if p.get("reprint_count"):
            d.text(f"Reprint {p.get('reprint_count')}", align="c")
        d.blank()
    supplier = p.get("supplier") if isinstance(p.get("supplier"), dict) else {}
    _supplier_block(d, supplier, p.get("shop_name") or "")
    d.rule()
    d.text(p.get("document_title") or "CREDIT NOTE", align="c", bold=True, size="tall")
    d.row("Credit note No:", p.get("credit_note_number"))
    when = _txt(p.get("issued_at_local")) or _local_dt(p.get("issued_at"), _txt(p.get("timezone")))
    if when:
        d.row("Date:", when)
    if p.get("original_invoice_number"):
        d.row("Against invoice:", p.get("original_invoice_number"))
    if p.get("original_invoice_date"):
        d.row("Invoice date:", _local_date(p.get("original_invoice_date")))
    buyer = p.get("buyer") if isinstance(p.get("buyer"), dict) else {}
    pos_code = _txt(buyer.get("place_of_supply_state"))
    if any(buyer.get(k) for k in ("name", "gstin", "address", "phone")):
        d.rule()
        _buyer_block(d, buyer)
    pos = p.get("place_of_supply")
    if isinstance(pos, dict) and (pos.get("state_name") or pos.get("state_code")):
        d.text(f"Place of supply: {_state(pos.get('state_name'), pos.get('state_code'))}")
    elif pos_code:
        d.text(f"Place of supply: state {pos_code}")
    d.rule()
    reason = _txt(p.get("reason_label") or p.get("reason_code"))
    if p.get("reason_note"):
        reason = f"{reason} - {_txt(p.get('reason_note'))}" if reason else _txt(p.get("reason_note"))
    if reason:
        d.text(f"Reason: {reason}")
    if p.get("refund_method_label") or p.get("refund_method"):
        d.text(f"Refund: {_txt(p.get('refund_method_label') or p.get('refund_method'))}")
    if p.get("restock"):
        d.text("Items returned to stock")
    d.rule()

    wide = d.cols >= 40
    if wide:
        d.columns([("Item", 22, "l"), ("Qty", 5, "r"), ("Rate", 10, "r"), ("Taxable", 11, "r")],
                  bold=True)
    else:
        d.row("Item", "Taxable", bold=True)
    d.rule()
    for ln in p.get("lines") or []:
        if not isinstance(ln, dict):
            continue
        name = _txt(ln.get("name")) or "Item"
        sac = _txt(ln.get("hsn_sac_code"))
        value_only = bool(ln.get("value_only"))
        qty = "-" if value_only else _qty(ln.get("quantity"), "")
        if wide:
            parts = _wrap(name, 21) or [name]
            d.columns([(parts[0], 22, "l"), (qty, 5, "r"),
                       ("" if value_only else _money(ln.get("unit_price")), 10, "r"),
                       (_money(ln.get("taxable_value")), 11, "r")])
            for rest in parts[1:]:
                d.line("  " + rest)
            _modifier_lines(d, ln, prices=True)
        else:
            d.row(name, _money(ln.get("taxable_value")))
            _modifier_lines(d, ln, prices=True)
            if not value_only:
                d.line(f"  {qty} x {_money(ln.get('unit_price'))}")
        notes = []
        if sac:
            notes.append(f"SAC {sac}")
        if value_only:
            notes.append("value only")
        if notes:
            d.line("  " + "  ".join(notes))
    d.rule()

    d.row("Taxable value", _money(p.get("taxable_total")))
    summary = [r for r in (p.get("tax_summary") or []) if isinstance(r, dict)]
    # Split rates as the server stored them on the lines, keyed by combined rate.
    split: dict[str, tuple[str, str]] = {}
    for ln in p.get("lines") or []:
        if isinstance(ln, dict):
            parts = [_dec(ln.get(k)) or Decimal("0") for k in ("cgst_rate", "sgst_rate", "igst_rate")]
            split.setdefault(_rate(sum(parts)), (_txt(ln.get("cgst_rate")), _txt(ln.get("sgst_rate"))))
    if summary and _nonzero(p.get("tax_total")):
        _tax_header(d)
        for row in summary:
            rate = row.get("rate_percent")
            if _nonzero(row.get("igst_amount")):
                _tax_row(d, "IGST", rate, row.get("taxable_value"), row.get("igst_amount"))
            else:
                cg, sg = split.get(_rate(rate), ("", ""))
                _tax_row(d, "CGST", cg, row.get("taxable_value"), row.get("cgst_amount"))
                _tax_row(d, "SGST", sg, row.get("taxable_value"), row.get("sgst_amount"))
                if not cg:
                    d.line(f"  (GST {_rate(rate)}%)")
        d.row("Total GST", _money(p.get("tax_total")), bold=True)
    if _nonzero(p.get("round_off")):
        d.row("Round off", _money(p.get("round_off")))
    d.row("CREDIT TOTAL", _money(p.get("total")), bold=True, size="tall")
    d.rule()
    if p.get("created_by"):
        d.text(f"Issued by: {_txt(p.get('created_by'))}")
    if p.get("approved_by"):
        d.text(f"Approved by: {_txt(p.get('approved_by'))}")
    d.blank()
    d.text("Customer signature: ____________", align="l")
    d.cut()
    return d


# --- Z / X REPORT -----------------------------------------------------------

_METHOD_ORDER = ("cash", "upi", "card")


def build_z_report(p: dict, cols: int = COLS_58, qr: bool = True) -> Doc:
    d = Doc(cols)
    tz = _txt(p.get("timezone"))
    local = p.get("local_times") if isinstance(p.get("local_times"), dict) else {}

    def when(key: str, iso: Any) -> str:
        return _txt(local.get(key)) or _local_dt(iso, tz)

    kind = _txt(p.get("kind")).lower() or "z"
    number = p.get("number")
    title = "Z REPORT" if kind == "z" else "X REPORT (not closed)"
    if kind == "z" and number:
        title = f"Z REPORT #{number}"
    shop = p.get("shop") if isinstance(p.get("shop"), dict) else {}
    branch = p.get("branch") if isinstance(p.get("branch"), dict) else {}
    session = p.get("session") if isinstance(p.get("session"), dict) else {}
    d.text(shop.get("name") or "MeelMate", align="c", bold=True)
    if branch.get("name"):
        d.text(f"{_txt(branch.get('name'))}" + (f" ({_txt(branch.get('code'))})" if branch.get("code") else ""),
               align="c")
    d.banner(title)
    d.rule()
    if session.get("business_date"):
        d.row("Business date:", _local_date(session.get("business_date")))
    if session.get("terminal_label"):
        d.row("Terminal:", session.get("terminal_label"))
    d.row("Opened:", when("opened_at", session.get("opened_at")))
    if session.get("opened_by"):
        d.row("Opened by:", session.get("opened_by"))
    close = p.get("close") if isinstance(p.get("close"), dict) else {}
    if close:
        d.row("Closed:", when("closed_at", close.get("closed_at")))
        if close.get("closed_by"):
            d.row("Closed by:", close.get("closed_by"))
    else:
        d.row("Up to:", when("period_end", session.get("period_end") or p.get("generated_at")))

    sales = p.get("sales") if isinstance(p.get("sales"), dict) else {}
    d.rule()
    d.text("SALES", bold=True)
    d.row("Bills", _txt(sales.get("bills")) or "0")
    d.row("Subtotal", _money(sales.get("subtotal")))
    if "item_discount" in sales or "no_charge" in sales:
        # 0.5.0 (line-discounts.md): discounted_bills = bills with a bill or item discount
        d.row("Discounted bills", _txt(sales.get("discounted_bills")) or "0")
        d.row("Bill discounts", _money(sales.get("discount_total")))
        d.row("Item discounts", _money(sales.get("item_discount")))
        n = _txt(sales.get("no_charge_lines"))
        d.row(f"Complimentary ({n} items)" if n and n != "0" else "Complimentary",
              _money(sales.get("no_charge")))
    else:  # Z reports from older servers (immutable snapshots reprint as issued)
        disc_label = "Discounts"
        if sales.get("discounted_bills"):
            disc_label = f"Discounts ({_txt(sales.get('discounted_bills'))} bills)"
        d.row(disc_label, _money(sales.get("discount_total")))
    d.row("Service charge", _money(sales.get("service_charge_total")))
    if _nonzero(sales.get("packing")):  # 0.5.0: packing-charge.md (shops with it on)
        d.row("Packing charge", _money(sales.get("packing")))
    d.row("Tax", _money(sales.get("tax_total")))
    d.row("Round off", _money(sales.get("round_off_total")))
    d.row("NET SALES", _money(sales.get("net_sales")), bold=True)

    tax_rows = [r for r in (sales.get("tax_by_rate") or []) if isinstance(r, dict)]
    if tax_rows:
        d.rule()
        d.text("GST BY RATE", bold=True)
        for r in tax_rows:
            d.row(f"GST {_rate(r.get('rate'))}% taxable", _money(r.get("taxable")))
            has_igst = _nonzero(r.get("igst"))
            if not has_igst or _nonzero(r.get("cgst")) or _nonzero(r.get("sgst")):
                d.row("  CGST", _money(r.get("cgst")))
                d.row("  SGST", _money(r.get("sgst")))
            if has_igst:
                d.row("  IGST", _money(r.get("igst")))
            d.row("  Tax", _money(r.get("tax")))

    payments = p.get("payments") if isinstance(p.get("payments"), dict) else {}
    d.rule()
    d.text("PAYMENTS", bold=True)
    for m in list(_METHOD_ORDER) + [k for k in payments if k not in _METHOD_ORDER]:
        v = payments.get(m)
        if not isinstance(v, dict):
            continue
        d.row(f"{m.upper()} ({_txt(v.get('count')) or 0})", _money(v.get("amount")))
        if _nonzero(v.get("tips")):
            d.row("  tips", _money(v.get("tips")))
    d.row("Total", _money(p.get("payments_total")), bold=True)

    refunds = p.get("refunds") if isinstance(p.get("refunds"), dict) else {}
    if _nonzero(p.get("refunds_total")) or any(
        isinstance(v, dict) and v.get("count") for v in refunds.values()
    ):
        d.rule()
        d.text("REFUNDS (CREDIT NOTES)", bold=True)
        for m, v in refunds.items():
            if isinstance(v, dict) and (v.get("count") or _nonzero(v.get("amount"))):
                d.row(f"{m.upper()} ({_txt(v.get('count')) or 0})", _money(v.get("amount")))
        d.row("Total", _money(p.get("refunds_total")), bold=True)

    voids = p.get("voids") if isinstance(p.get("voids"), dict) else {}
    if voids:
        d.rule()
        d.text("VOIDS", bold=True)
        d.row("Lines", _txt(voids.get("lines")) or "0")
        d.row("Quantity", _txt(voids.get("quantity")) or "0")
        d.row("Value", _money(voids.get("value")))
        d.row("Cancelled orders", _txt(voids.get("cancelled_orders")) or "0")

    cash = p.get("cash") if isinstance(p.get("cash"), dict) else {}
    d.rule()
    d.text("CASH DRAWER", bold=True)
    d.row("Opening float", _money(cash.get("opening_float")))
    d.row("Cash sales", _money(cash.get("cash_sales")))
    if _nonzero(cash.get("cash_tips")):
        d.row("Cash tips", _money(cash.get("cash_tips")))
    d.row("Pay-ins", _money(cash.get("pay_ins")))
    d.row("Pay-outs", f"-{_money(cash.get('pay_outs'))}")
    d.row("Cash refunds", f"-{_money(cash.get('cash_refunds'))}")
    expected = close.get("expected_cash") if close else cash.get("expected_cash")
    if expected is not None:
        d.row("Expected cash", _money(expected), bold=True)
    elif p.get("cash_hidden"):
        d.row("Expected cash", "hidden")
    if close:
        d.row("Counted cash", _money(close.get("counted_cash")), bold=True)
        d.row("Variance", _money(close.get("variance")), bold=True)
        if close.get("variance_approved_by"):
            d.row("Variance approved", close.get("variance_approved_by"))
        denoms = close.get("denominations")
        if isinstance(denoms, dict) and denoms:
            d.text("Denominations:")
            for note, count in denoms.items():
                d.line(f"  {_txt(note)} x {_txt(count)}"[: d.cols])

    moves = [m for m in (p.get("cash_movements") or []) if isinstance(m, dict)]
    if moves:
        d.rule()
        d.text("PAY-IN / PAY-OUT", bold=True)
        for m in moves:
            sign = "-" if m.get("kind") == "pay_out" else "+"
            d.row(f"{sign} {_txt(m.get('reason'))}", _money(m.get("amount")))

    d.rule()
    d.row("Open bills", _txt(p.get("open_bills_count")) or "0")
    if p.get("open_orders_count") is not None:
        d.row("Open orders", _txt(p.get("open_orders_count")))
    if close.get("force_closed"):
        d.text("FORCE CLOSED", bold=True)
        if close.get("force_close_reason"):
            d.text(f"Reason: {_txt(close.get('force_close_reason'))}")
        if close.get("force_approved_by"):
            d.text(f"By: {_txt(close.get('force_approved_by'))}")
    if close.get("notes"):
        d.text(f"Notes: {_txt(close.get('notes'))}")
    d.text(f"Printed: {when('generated_at', p.get('generated_at'))}")
    d.blank()
    d.text("Manager signature: ____________")
    d.cut()
    return d


# --- KOT --------------------------------------------------------------------

KOT_LAYOUT_DEFAULTS = {
    "show_station": True,  # station name header (KITCHEN / BAR) when the job has one
    "big_items": False,    # item lines double height (easier to read across a kitchen)
    "show_seat": True,
    "show_notes": True,
    "copies": 1,           # 1..3 slips per KOT
}


def resolve_kot_layout(kot_layout: Any, station_code: Any = "") -> dict:
    """config ``kot_layout``: ``{"default": {...}, "<station code>": {...}}`` merged."""
    out = dict(KOT_LAYOUT_DEFAULTS)
    if isinstance(kot_layout, dict):
        for key in ("default", _txt(station_code).lower()):
            part = kot_layout.get(key) if key else None
            if isinstance(part, dict):
                out.update({k: v for k, v in part.items() if k in KOT_LAYOUT_DEFAULTS})
    try:
        out["copies"] = max(1, min(int(out.get("copies") or 1), 3))
    except (TypeError, ValueError):
        out["copies"] = 1
    for key in ("show_station", "big_items", "show_seat", "show_notes"):
        out[key] = bool(out[key])
    return out


def build_kot(p: dict, cols: int = COLS_58, qr: bool = True, layout: dict | None = None) -> Doc:
    """KOT: station header, ``TOKEN 23`` (takeaway, 0.5.0), banner (ADD-ON / CANCEL),
    order + KOT no, tall table, items + qty, modifiers ("  + Name", 0.5.0), kitchen note
    ("  > note", ≤ 80 wrapped, 0.5.0).
    ``layout`` = resolved per-station options (``resolve_kot_layout``)."""
    lay = layout or resolve_kot_layout(None)
    d = Doc(cols)
    d.spacing(20)
    station = _txt(p.get("station_name"))
    if station and lay["show_station"]:
        d.text(station.upper(), align="c", bold=True, size="big")
    _token_block(d, p)  # 0.5.0: "TOKEN 23" (takeaway-tokens.md)
    kot_type = _txt(p.get("kot_type")).lower()
    if kot_type == "cancel":
        d.banner("*** CANCEL KOT ***")
    elif kot_type == "addon" or p.get("is_addon"):
        d.banner("** ADD-ON **")

    order = _txt(p.get("order_number"))
    seq = _txt(p.get("kot_seq"))
    left = f"Kot No {order}" if order else "Kot No"
    if seq and seq != "1":
        left = f"{left}-{seq}"
    d.row(left, _txt(p.get("sent_at_local")))

    table = _txt(p.get("table_label")) or "Takeaway"
    if table.lower() == "takeaway":
        label = "TAKEAWAY"
    elif _token_text(p):
        label = table  # a takeaway with its own label ("Parcel - Ali"), not a table
    else:
        label = f"Table {table}"
    d.text(label, align="c", size="tall")
    if p.get("order_type") and _txt(p.get("order_type")).lower() not in ("dine_in", "dine-in"):
        d.text(_txt(p.get("order_type")).replace("_", " ").upper(), align="c")

    name_w = d.cols - 6
    d.rule()
    d.row("# Item", "Qty", bold=True)
    d.rule()

    total_qty = Decimal("0")
    for i, row in enumerate([r for r in (p.get("lines") or []) if isinstance(r, dict)], 1):
        qty_raw = _qty(row.get("quantity"))
        # A crossed row on a full-order supplier slip came off the tray: not in Total Qty.
        if not (row.get("cancelled") and kot_type != "cancel"):
            total_qty += _dec(qty_raw) or Decimal("1")
        name = _txt(row.get("name"))
        seat = _txt(row.get("seat"))
        if seat and lay["show_seat"]:
            name = f"{name} [{seat}]"
        cancelled = bool(row.get("cancelled")) or kot_type == "cancel"
        prefix = "X " if cancelled and kot_type != "cancel" else ""
        parts = _wrap(f"{i} {prefix}{name}", name_w) or [f"{i}"]
        qty_s = f"-{qty_raw}" if cancelled else qty_raw
        size = "tall" if lay["big_items"] else "n"
        d.line(parts[0].ljust(d.cols - len(qty_s)) + qty_s, bold=True, size=size)
        for rest in parts[1:]:
            d.line("  " + rest, size=size)
        # "  + Extra cheese" per modifier, item size (kitchen reads them across the pass)
        _modifier_lines(d, row, prices=False, size=size,
                        limit=KOT_MAX_MODIFIERS, max_len=KOT_MODIFIER_MAX_LEN)
        if lay["show_notes"]:
            _note_lines(d, row, size=size)
        if row.get("cancelled") and kot_type != "cancel":
            d.line("  ** CANCELLED **")

    d.rule()
    qty_label = f"{total_qty.normalize():f}" if total_qty else "0"
    d.row("Cancelled Qty" if kot_type == "cancel" else "Total Qty", qty_label, bold=True)
    if p.get("reason"):
        d.text(f"Reason: {_txt(p.get('reason'))}")
    if p.get("staff_name"):
        d.text(f"By: {_txt(p.get('staff_name'))}")
    d.spacing(None)
    d.cut()
    if lay["copies"] > 1:
        d.ops = d.ops * lay["copies"]
    return d


# --- table move slip (agent 0.5.0, table-moves.md) ---------------------------

def build_kot_move(p: dict, cols: int = COLS_58, qr: bool = True, layout: dict | None = None) -> Doc:
    """Food already being cooked changed table: station header, ``** TABLE MOVE **``,
    ``T3 -> T5`` (double size), order number + time, the moved lines (qty, seat,
    modifiers, kitchen note) and ``Deliver to T5 - do not cook again``. Never a KOT:
    nothing to cook."""
    lay = layout or resolve_kot_layout(None)
    d = Doc(cols)
    d.spacing(20)
    station = _txt(p.get("station_name"))
    if station and lay["show_station"]:
        d.text(station.upper(), align="c", bold=True, size="big")
    _token_block(d, p)  # 0.5.0: lines landed on a takeaway ticket with a token
    d.banner("** TABLE MOVE **")
    src = _txt(p.get("from_table")) or "Takeaway"
    dst = _txt(p.get("to_table")) or "Takeaway"
    d.text(f"{src} -> {dst}", align="c", bold=True, size="big")

    order = _txt(p.get("order_number"))
    d.row(f"Kot No {order}" if order else "Kot No", _txt(p.get("sent_at_local")))
    to_order = _txt(p.get("to_order_number"))
    if to_order and to_order != order:
        d.text(f"Now on {to_order}")

    name_w = d.cols - 6
    d.rule()
    d.row("# Item", "Qty", bold=True)
    d.rule()
    total_qty = Decimal("0")
    size = "tall" if lay["big_items"] else "n"
    for i, row in enumerate([r for r in (p.get("lines") or []) if isinstance(r, dict)], 1):
        qty = _qty(row.get("quantity"))
        total_qty += _dec(qty) or Decimal("1")
        name = _txt(row.get("name"))
        seat = _txt(row.get("seat"))
        if seat and lay["show_seat"]:
            name = f"{name} [{seat}]"
        parts = _wrap(f"{i} {name}", name_w) or [f"{i}"]
        d.line(parts[0].ljust(d.cols - len(qty)) + qty, bold=True, size=size)
        for rest in parts[1:]:
            d.line("  " + rest, size=size)
        _modifier_lines(d, row, prices=False, size=size,
                        limit=KOT_MAX_MODIFIERS, max_len=KOT_MODIFIER_MAX_LEN)
        if lay["show_notes"]:
            _note_lines(d, row, size=size)
    d.rule()
    d.row("Moved Qty", f"{total_qty.normalize():f}" if total_qty else "0", bold=True)
    d.text(f"Deliver to {dst} - do not cook again", align="c", bold=True)
    d.spacing(None)
    d.cut()
    if lay["copies"] > 1:
        d.ops = d.ops * lay["copies"]
    return d


# --- expense voucher (1.2.8, expenses.md § Voucher) ---------------------------

def build_expense_voucher(p: dict, cols: int = COLS_58, qr: bool = True) -> Doc:
    """Expense / salary voucher (1.2.8): shop name + address, title (COPY / CANCELLED under it),
    the server's ``rows`` label-left / value-right, a big AMOUNT, then the ``footer`` lines with a
    blank line before "Received". Every word comes from the server; nothing is computed."""
    d = Doc(cols)
    shop = _txt(p.get("shop_name"))
    if shop:
        d.text(shop, align="c", bold=True, size="tall")
    if _txt(p.get("address")):
        d.text(p.get("address"), align="c")
    d.rule()
    d.text(p.get("title") or "EXPENSE VOUCHER", align="c", bold=True, size="tall")
    if p.get("is_copy"):
        d.text("COPY", align="c", bold=True)
    if p.get("cancelled"):
        d.text("** CANCELLED **", align="c", bold=True)
        if _txt(p.get("cancel_reason")):
            d.text(f"Reason: {_txt(p.get('cancel_reason'))}", align="c")
    d.rule()
    rows = [r for r in (p.get("rows") or []) if isinstance(r, dict)]
    if not rows:  # older / partial payloads: build the rows from the named fields
        rows = [{"label": lbl, "value": p.get(key)} for lbl, key in (
            ("Voucher", "number"), ("Date", "date_local"), ("Type", "type"), ("Staff", "staff_name"),
            ("For", "salary_month"), ("Paid to", "paid_to"), ("Note", "note"), ("Paid by", "method"))]
    for r in rows:
        value = _txt(r.get("value"))
        if value:
            d.row(f"{_txt(r.get('label'))}:", value)
    d.rule()
    _grand_total(d, _money(p.get("amount")), label="AMOUNT")
    d.rule()
    footer = [_txt(f) for f in (p.get("footer") or []) if _txt(f)]
    if not footer:
        footer = [f"Given by: {_txt(p.get('given_by'))}" if _txt(p.get("given_by")) else "",
                  "Received: ________________"]
        footer = [f for f in footer if f]
    for line in footer:
        if line.lower().startswith("received"):
            d.blank()
        d.text(line)
    d.cut()
    return d


# --- sales statement (1.3.0, reporting.md § Print on bill printer) -------------

def build_sales_statement(p: dict, cols: int = COLS_58, qr: bool = True) -> Doc:
    """Reports › Print on bill printer (1.3.0): shop name, branch, SALES STATEMENT, the period
    lines, printed at, each section (heading, label-left / value-right, strong rows bold), the
    items sold (name wrapping, then qty and amount on the right), the note and the footer.
    Every word comes from the server; nothing is computed."""
    d = Doc(cols)
    if _txt(p.get("shop_name")):
        d.text(p.get("shop_name"), align="c", bold=True, size="tall")
    if _txt(p.get("branch_name")):
        d.text(p.get("branch_name"), align="c")
    d.rule()
    d.text(p.get("title") or "SALES STATEMENT", align="c", bold=True, size="tall")
    for line in p.get("period_lines") or []:
        if _txt(line):
            d.text(line, align="c")
    if _txt(p.get("printed_at")):
        d.text(f"Printed {_txt(p.get('printed_at'))}", align="c")
    for sec in p.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        d.rule()
        if _txt(sec.get("heading")):
            d.text(_txt(sec.get("heading")).upper(), bold=True)
        for row in sec.get("rows") or []:
            if isinstance(row, dict) and _txt(row.get("label")):
                d.row(row.get("label"), row.get("value"), bold=bool(row.get("strong")))
    items = [i for i in (p.get("items") or []) if isinstance(i, dict) and _txt(i.get("name"))]
    d.rule()
    d.text(_txt(p.get("items_heading") or "Items sold").upper(), bold=True)
    if p.get("items_top_only"):
        d.text("Top 10 only")
    if not items:
        d.text("No closed bills")
    for item in items:
        qty, amount = _txt(item.get("qty")), _txt(item.get("amount"))
        right = f"{qty} x  {amount}" if qty else amount
        name = _txt(item.get("name"))
        if len(name) + 1 + len(right) <= d.cols:
            d.row(name, right)
        else:  # long name: its own line(s), then qty and amount on the right (58 mm stays readable)
            d.text(name)
            d.line(right.rjust(d.cols))
    if _txt(p.get("items_note")):
        d.text(p.get("items_note"))
    d.rule()
    if _txt(p.get("footer")):
        d.text(p.get("footer"), align="c")
    d.cut()
    return d


# --- cash drawer ------------------------------------------------------------

def build_drawer_kick(p: dict, cols: int = COLS_58, qr: bool = True) -> Doc:
    """Pulse only — no paper, no cut. Preview shows what triggered it."""
    d = Doc(cols)
    d.drawer(p.get("pin", 0), p.get("pulse_on_ms", 100), p.get("pulse_off_ms", 500))
    if _txt(p.get("reason")) == "no_sale":
        d.note(f"No sale: {_txt(p.get('note'))}".rstrip(": "))
    else:
        d.note(f"Cash payment {_txt(p.get('invoice_number'))} {_txt(p.get('amount'))}".strip())
    who = " ".join(x for x in (_txt(p.get("by")), _txt(p.get("at_local"))) if x)
    if who:
        d.note(f"By {who}")
    return d


# --- copies (0.7.0) ----------------------------------------------------------

MAX_COPIES = 3
# CGST Rule 48(2): an invoice for a service (restaurant food is one) is issued in duplicate.
BILL_COPY_LABELS = ("ORIGINAL FOR RECIPIENT", "DUPLICATE FOR SUPPLIER")


def payload_copies(payload: dict) -> int | None:
    """Server ``copies`` (set by superadmin, print-jobs.md § Copies), clamped 1..3.

    ``None`` = the server sent none: KOTs keep ``kot_layout.copies`` from config, others print
    once. A DUPLICATE always prints once."""
    raw = payload.get("copies")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    if payload.get("is_duplicate"):
        return 1
    return max(1, min(n, MAX_COPIES))


def bill_copy_label(index: int, total: int) -> str:
    """Line on copy ``index`` (0-based) of ``total`` bill copies; none for a single copy."""
    if total < 2:
        return ""
    return BILL_COPY_LABELS[index] if index < len(BILL_COPY_LABELS) else "EXTRA COPY"


# --- dispatch ---------------------------------------------------------------

BUILDERS = {
    "bill": build_bill,
    "kot": build_kot,
    "kot_move": build_kot_move,
    "credit_note": build_credit_note,
    "z_report": build_z_report,
    "drawer_kick": build_drawer_kick,
    "expense_voucher": build_expense_voucher,
    "sales_statement": build_sales_statement,
}


def build_job(
    job: dict[str, Any], cols: int = COLS_58, qr: bool = True, kot_layout: Any = None
) -> Doc:
    kind = (job.get("kind") or "").lower()
    payload = job.get("payload") or {}
    copies = payload_copies(payload)
    if kind in ("kot", "kot_move"):
        station = payload.get("station_code") or job.get("station_code") or ""
        build = build_kot_move if kind == "kot_move" else build_kot
        layout = resolve_kot_layout(kot_layout, station)
        if copies is not None:  # superadmin's number wins over config.yaml
            layout["copies"] = copies
        return build(payload, cols=cols, qr=qr, layout=layout)
    builder = BUILDERS.get(kind)
    if builder is None:
        # Server may send a kind this agent build does not know yet.
        if payload.get("document_title") == "CREDIT NOTE":
            builder = build_credit_note
        elif "from_table" in payload and "to_table" in payload:
            builder = build_kot_move
        elif payload.get("kind") in ("z", "x") and "sales" in payload:
            builder = build_z_report
        elif payload.get("doc") == "expense_voucher":
            builder = build_expense_voucher
        elif payload.get("doc") == "sales_statement":
            builder = build_sales_statement
    if builder is None:
        d = Doc(cols)
        d.text(f"Unknown job kind: {kind}")
        d.text("Update MeelMate Print.")
        d.cut(3)
        return d
    if builder is build_drawer_kick or not copies or copies < 2:
        return builder(payload, cols=cols, qr=qr)
    d = Doc(cols)
    for i in range(copies):  # each copy is a full slip ending in its own cut
        if builder is build_bill:
            part = build_bill(payload, cols=cols, qr=qr, copy_label=bill_copy_label(i, copies))
        else:
            part = builder(payload, cols=cols, qr=qr)
        d.ops.extend(part.ops)
    return d


def decorate(doc: Doc, kind: str, *, logo: Any = None, reprint: bool = False, buzzer: bool = False) -> Doc:
    """1.2.7 extras around a built slip: the shop logo on top of a BILL (``logo`` = (width_bytes,
    height, data) raster), a big REPRINT line on top (tray reprint), the KOT buzzer at the end."""
    head: list[tuple] = []
    if reprint:
        head.append(("text", "REPRINT", "c", True, "big"))
    if logo and kind == "bill":
        wb, h, data = logo
        head.append(("raster", int(wb), int(h), bytes(data)))
    if head:
        doc.ops[0:0] = head
    if buzzer and kind in ("kot", "kot_move"):
        doc.beep(3, 2)
    return doc


def render_job(
    job: dict[str, Any],
    cols: int = COLS_58,
    qr: bool = True,
    kot_layout: Any = None,
    cut: str = "full",
    feed_before_cut: int = 0,
    *,
    logo: Any = None,
    reprint: bool = False,
    buzzer: bool = False,
) -> bytes:
    doc = build_job(job, cols=cols, qr=qr, kot_layout=kot_layout)
    decorate(doc, str(job.get("kind") or "").lower(), logo=logo, reprint=reprint, buzzer=buzzer)
    return to_escpos(doc, cut=cut, feed_before_cut=feed_before_cut)


def build_test_page(label: str, paper_mm: int, cols: int, name: str = "") -> Doc:
    """Local test page on the paper the agent prints on (0.8.0): MEELMATE, the printer's
    name (0.10.x), the transport label, "Paper 80mm - 48 columns" and a rule exactly that
    wide (it wraps or stops short when the paper setting does not match the roll)."""
    doc = Doc(cols)
    doc.text("MEELMATE", align="c", size="big")
    if name:
        doc.text(name, align="c", bold=True)
    doc.text(label, align="c")
    doc.text(f"Paper {paper_mm}mm - {cols} columns", align="c")
    doc.rule()
    doc.text("print-agent --test-page")
    doc.cut(4)
    return doc


def preview_job(job: dict[str, Any], cols: int = COLS_58, kot_layout: Any = None) -> str:
    return to_text(build_job(job, cols=cols, qr=True, kot_layout=kot_layout))


def render_bill(p: dict[str, Any], cols: int = COLS_58, qr: bool = True) -> bytes:
    return to_escpos(build_bill(p, cols=cols, qr=qr))


def render_kot(p: dict[str, Any], cols: int = COLS_58, layout: dict | None = None) -> bytes:
    return to_escpos(build_kot(p, cols=cols, layout=layout))


def render_kot_move(p: dict[str, Any], cols: int = COLS_58, layout: dict | None = None) -> bytes:
    return to_escpos(build_kot_move(p, cols=cols, layout=layout))


def render_drawer_kick(p: dict[str, Any]) -> bytes:
    return to_escpos(build_drawer_kick(p))


def render_credit_note(p: dict[str, Any], cols: int = COLS_58) -> bytes:
    return to_escpos(build_credit_note(p, cols=cols))


def render_z_report(p: dict[str, Any], cols: int = COLS_58) -> bytes:
    return to_escpos(build_z_report(p, cols=cols))


# --- paper used per slip (agent 1.2.6, print-agent.md § Paper low + printer check) -----------
#
# Thermal receipt printers are ~203 dpi (8 dots per mm). Assumptions (no printer reports it):
# - a normal line feeds 30 dots (ESC 2 "default spacing" on 203-dpi ESC/POS printers = 3.75 mm);
#   after ``ESC 3 n`` (Doc.spacing) it feeds n dots;
# - a double-height line ("tall" / "big", 48-dot glyphs) feeds 2 default lines (60 dots, 7.5 mm);
#   the renderer always switches back to default spacing before one;
# - a feed / blank line / cut feed feeds the current spacing per line; extra "paper before the
#   cut" lines too; the cut itself feeds nothing more;
# - a native QR is (17 + 4 x version) modules x module dots, plus its line feed; the version is
#   the smallest that holds the data in byte mode at error level M;
# - no raster images are printed by this renderer (a logo would add its height in dots).
DOTS_PER_MM = 203 / 25.4
LINE_DOTS = 30
TALL_LINE_DOTS = 2 * LINE_DOTS
_QR_BYTES_M = (14, 26, 42, 62, 84, 106, 122, 152, 180, 213, 251, 287, 331, 362, 412, 450, 504, 560, 624, 666)


def qr_dots(data: str, module: int = 5) -> int:
    size = len((data or "").encode("ascii", errors="replace"))
    version = next((i + 1 for i, cap in enumerate(_QR_BYTES_M) if size <= cap), len(_QR_BYTES_M))
    module = max(1, min(int(module), 16))
    return (17 + 4 * version) * module


def doc_paper_mm(doc: Doc, feed_before_cut: int = 0) -> int:
    """Paper one rendered slip uses, in whole mm (see the assumptions above)."""
    extra = max(0, min(int(feed_before_cut or 0), 8))
    spacing = LINE_DOTS
    dots = 0
    for op in doc.ops:
        kind = op[0]
        if kind == "text":
            dots += TALL_LINE_DOTS if op[4] != "n" else spacing
        elif kind == "segs":
            dots += TALL_LINE_DOTS if op[3] != "n" else spacing
        elif kind == "feed":
            dots += spacing * int(op[1])
        elif kind == "qr":
            dots += qr_dots(op[1], op[2]) + spacing
        elif kind == "spacing":
            spacing = LINE_DOTS if op[1] is None else max(16, min(int(op[1]), 60))
        elif kind == "cut":
            dots += spacing * extra
        elif kind == "raster":
            dots += int(op[2])  # 1.2.7 logo: its height in dots
    return int(round(dots / DOTS_PER_MM))


def job_paper_mm(job: dict[str, Any], cols: int = COLS_58, qr: bool = True, kot_layout: Any = None,
                 feed_before_cut: int = 0, *, logo: Any = None, reprint: bool = False) -> int:
    """``paper_used_mm`` for the printed ack: 0 when the job can't be measured."""
    try:
        doc = build_job(job, cols=cols, qr=qr, kot_layout=kot_layout)
        decorate(doc, str(job.get("kind") or "").lower(), logo=logo, reprint=reprint)
        return doc_paper_mm(doc, feed_before_cut)
    except Exception:
        return 0


def build_check_slip(name: str = "", feed_before_cut: int = 0) -> Doc:
    """Printer check slip (1.2.6): a 58 mm and an 80 mm ruler (32 / 48 Font A characters =
    the full print width of each paper), then a full cut. On 58 mm paper the 80 mm ruler breaks
    onto a second line; on 80 mm paper it runs edge to edge."""
    doc = Doc(COLS_80)
    doc.text("MEELMATE PRINTER CHECK", align="c", bold=True)
    if name:
        doc.text(name, align="c")
    doc.blank()
    doc.line("58 mm ruler (one full line on 58 mm paper):")
    doc.line("[58" + "=" * (COLS_58 - 6) + "58]")
    doc.blank()
    doc.line("80 mm ruler (one full line on 80 mm paper):")
    doc.line("[80" + "=" * (COLS_80 - 6) + "80]")
    doc.blank()
    doc.line("Did the paper cut below this line?")
    doc.cut(CUT_FEED)
    return doc
