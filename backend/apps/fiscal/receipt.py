"""Printable credit note payload (JSON-safe strings) — docs/v2/types/credit-notes.md."""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal

from apps.fiscal.models import CreditNote


def _s(value) -> str:
    return str(value if value is not None else "0.00")


def _rate(value: Decimal) -> str:
    return format(Decimal(value).normalize(), "f") if value else "0"


def _user_name(user) -> str:
    if user is None:
        return ""
    return getattr(user, "login_name", "") or getattr(user, "email", "") or ""


def build_credit_note_receipt(note: CreditNote) -> dict:
    lines = list(note.lines.all())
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
        "supplier": note.supplier_snapshot or {},
        "buyer": note.buyer_snapshot or {},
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
