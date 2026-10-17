"""Printable credit note payload (JSON-safe strings) — docs/v2/types/credit-notes.md."""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal

from apps.catalog.modifier_services import modifier_display_rows
from apps.core import gst
from apps.fiscal.models import CreditNote


def _s(value) -> str:
    return str(value if value is not None else "0.00")


def _rate(value: Decimal) -> str:
    return format(Decimal(value).normalize(), "f") if value else "0"


def _user_name(user) -> str:
    if user is None:
        return ""
    return getattr(user, "login_name", "") or getattr(user, "email", "") or ""


def _supplier_block(note: CreditNote) -> dict:
    """Same supplier block shape as the invoice receipt (billing/receipt.py), from the
    snapshot frozen on the note (= the original invoice's ``supplier_snapshot``)."""
    snap = dict(note.supplier_snapshot or {})
    invoice_snap = dict(getattr(note.invoice, "supplier_snapshot", None) or {})
    tenant = note.tenant

    def pick(key: str, default=""):
        if snap.get(key) not in (None, ""):
            return snap[key]
        if invoice_snap.get(key) not in (None, ""):
            return invoice_snap[key]
        return default

    address_lines = list(pick("address_lines", []) or [])
    if not address_lines:  # fallback snapshot shape (address_line1/2, city, pincode)
        city_pin = " ".join(p for p in (snap.get("city") or "", snap.get("pincode") or "") if p)
        address_lines = [
            p for p in (snap.get("address_line1"), snap.get("address_line2"), city_pin) if p
        ]
    state_code = pick("state_code") or ""
    return {
        "legal_name": pick("legal_name") or tenant.legal_name or tenant.name,
        "trade_name": pick("trade_name") or tenant.name,
        "branch_name": pick("branch_name") or "",
        "gstin": pick("gstin") or "",
        "fssai_license": pick("fssai_license") or "",
        "address_lines": address_lines,
        "state_code": state_code,
        "state_name": pick("state_name") or gst.state_name(state_code),
        "phone": pick("phone") or getattr(tenant, "phone", "") or "",
        "tax_regime": pick("tax_regime") or "regular",
    }


def build_credit_note_receipt(note: CreditNote) -> dict:
    lines = list(note.lines.all())
    supplier = _supplier_block(note)
    buyer = dict(note.buyer_snapshot or {})
    # Place of supply as frozen on the original invoice at close (blank → outlet state).
    pos_code = (
        buyer.get("place_of_supply_state")
        or getattr(note.invoice, "place_of_supply_state", "")
        or supplier["state_code"]
    )
    gst_mode = (note.currency_code or "INR").upper() == "INR"
    # Tax reversal grouped by combined GST rate (CGST+SGST or IGST).
    summary: "OrderedDict[str, dict]" = OrderedDict()
    for ln in lines:
        rate = ln.cgst_rate + ln.sgst_rate + ln.igst_rate
        key = _rate(rate)
        row = summary.setdefault(
            key,
            {
                "rate_percent": key,
                "taxable_value": Decimal("0"),
                "cgst_amount": Decimal("0"),
                "sgst_amount": Decimal("0"),
                "igst_amount": Decimal("0"),
            },
        )
        row["taxable_value"] += ln.taxable_value
        row["cgst_amount"] += ln.cgst_amount
        row["sgst_amount"] += ln.sgst_amount
        row["igst_amount"] += ln.igst_amount

    return {
        "document_title": "CREDIT NOTE",
        "id": str(note.id),
        "credit_note_number": note.number,
        "issued_at": note.issued_at.isoformat(),
        "is_duplicate": note.reprint_count > 0,
        "reprint_count": note.reprint_count,
        "currency_code": note.currency_code,
        "original_invoice_id": str(note.invoice_id),
        "original_invoice_number": note.original_invoice_number,
        "original_invoice_date": (
            note.original_invoice_date.isoformat() if note.original_invoice_date else None
        ),
        "supplier": supplier,
        "buyer": buyer,
        "place_of_supply": (
            {"state_code": pos_code, "state_name": gst.state_name(pos_code)}
            if gst_mode and pos_code
            else None
        ),
        "inter_state": bool(
            gst_mode
            and (
                note.igst_total
                or (pos_code and supplier["state_code"] and pos_code != supplier["state_code"])
            )
        ),
        "mode": note.mode,
        "reason_code": note.reason_code,
        "reason_label": CreditNote.Reason(note.reason_code).label,
        "reason_note": note.reason_note,
        "refund_method": note.refund_method,
        "refund_method_label": CreditNote.RefundMethod(note.refund_method).label,
        "restock": note.restock,
        "lines": [
            {
                "name": ln.name_snapshot,
                "hsn_sac_code": ln.hsn_sac_code,
                "quantity": format(ln.quantity.normalize(), "f"),
                "unit_price": _s(ln.unit_price),
                "taxable_value": _s(ln.taxable_value),
                "cgst_rate": _rate(ln.cgst_rate),
                "sgst_rate": _rate(ln.sgst_rate),
                "igst_rate": _rate(ln.igst_rate),
                "cgst_amount": _s(ln.cgst_amount),
                "sgst_amount": _s(ln.sgst_amount),
                "igst_amount": _s(ln.igst_amount),
                "line_total": _s(ln.line_total),
                "value_only": ln.quantity == 0,
                "modifiers": modifier_display_rows(ln.modifiers),
            }
            for ln in lines
        ],
        "tax_summary": [
            {k: (_s(v) if isinstance(v, Decimal) else v) for k, v in row.items()}
            for row in summary.values()
        ],
        "taxable_total": _s(note.taxable_total),
        "cgst_total": _s(note.cgst_total),
        "sgst_total": _s(note.sgst_total),
        "igst_total": _s(note.igst_total),
        "tax_total": _s(note.tax_total),
        "round_off": _s(note.round_off),
        "total": _s(note.total),
        "created_by": _user_name(note.created_by),
        "approved_by": _user_name(note.approved_by),
    }
