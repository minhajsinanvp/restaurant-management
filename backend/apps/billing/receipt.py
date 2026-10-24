"""Receipt payload (Rule 46 CGST Rules) for browser print + ESC/POS print agent.

Contract: docs/v2/types/receipt.md. Closed bills render from ``supplier_snapshot`` —
never from live tenant data. All money values are strings (2 dp).
"""
from __future__ import annotations

from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from apps.billing.amount_words import rupees_in_words
from apps.billing.legal import effective_place_of_supply, invoice_supplier, is_gst_currency
from apps.billing.models import Invoice
from apps.billing.tax_engine import rate_summary
from apps.catalog.modifier_services import modifier_display_rows
from apps.core import gst
from apps.core.models import Tenant
from apps.core.tax_services import invoice_tax_display
from apps.orders.models import Order

SERVICE_CHARGE_LABEL = "Service charge (voluntary)"
# tax-profile.md § Tax-inclusive prices: printed in the legend slot (older agents too).
INCLUSIVE_LEGEND = "Prices are inclusive of GST"
DEFAULT_FOOTER = "Thank you — visit again"
# receipt.md § Compact bill: quick-bill orders print the short layout.
LAYOUT_FULL = "full"
LAYOUT_COMPACT = "compact"
PRE_BILL_TITLE = "PRE-BILL (NOT A TAX INVOICE)"
# Not GST registered: no tax invoice and no bill of supply (CGST Act s.31/s.32), a plain bill.
UNREGISTERED_TITLE = "BILL"
DOCUMENT_TITLES = {
    Invoice.DocumentType.TAX_INVOICE: "TAX INVOICE",
    Invoice.DocumentType.BILL_OF_SUPPLY: "BILL OF SUPPLY",
}


def _s(value) -> str | None:
    if value is None:
        return None
    return f"{Decimal(value):.2f}"


def _qty(value) -> str:
    d = Decimal(value).normalize()
    return f"{d:f}"


def _rate(value) -> str:
    d = Decimal(value or 0).quantize(Decimal("0.01"))
    text = f"{d:f}".rstrip("0").rstrip(".")
    return text or "0"


def _local(dt, tz_name: str) -> str:
    if dt is None:
        return ""
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return dt.astimezone(tz).strftime("%d-%m-%Y %I:%M %p")


def upi_uri(*, vpa: str, payee: str, amount: Decimal, note: str) -> str:
    return (
        f"upi://pay?pa={quote(vpa, safe='@.-_')}"
        f"&pn={quote(payee, safe='')}"
        f"&am={Decimal(amount):.2f}"
        f"&cu=INR"
        f"&tn={quote(note, safe='')}"
    )


def _line_discount(ln) -> dict | None:
    """Item adjustment (line-discounts.md) — ``None`` when the line has none."""
    from apps.billing.line_discounts import LineDiscountType

    kind = ln.discount_type or LineDiscountType.NONE
    if kind == LineDiscountType.NONE:
        return None
    if kind == LineDiscountType.PERCENT:
        value = _rate(ln.discount_value)
    elif kind == LineDiscountType.NC:
        value = "100"
    else:
        value = _s(ln.discount_value)
    return {
        "type": kind,
        "value": value,
        "reason": ln.discount_reason or "",
        "amount": _s(ln.discount_amount),
    }


def _linked_order(tenant: Tenant, invoice: Invoice):
    order = (
        Order.objects.for_tenant(tenant)
        .filter(invoice=invoice)
        .order_by("-created_at")
        .first()
    )
    if order is None:
        # Split-bill: invoice linked via OrderLine, not always Order.invoice
        from apps.orders.models import OrderLine

        line = (
            OrderLine.objects.for_tenant(tenant)
            .filter(invoice=invoice)
            .select_related("order")
            .first()
        )
        order = line.order if line else None
    return order


def build_receipt(*, tenant: Tenant, invoice: Invoice) -> dict:
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    from apps.billing.services import invoice_amount_due, invoice_amount_paid

    order = _linked_order(tenant, invoice)
    supplier = invoice_supplier(invoice)
    currency = invoice.currency_code or supplier.get("currency_code") or "INR"
    gst_mode = is_gst_currency(currency)
    regime = supplier.get("tax_regime") or Tenant.TaxRegime.REGULAR
    # Composition and unregistered shops collect no GST (shop-profile.md § Regimes).
    no_tax = invoice.document_type == Invoice.DocumentType.BILL_OF_SUPPLY or (
        gst_mode and regime in Tenant.NO_TAX_REGIMES
    )
    unregistered = gst_mode and regime == Tenant.TaxRegime.UNREGISTERED
    document_type = (
        Invoice.DocumentType.BILL_OF_SUPPLY if no_tax else invoice.document_type
    )
    tz_name = supplier.get("timezone") or tenant.timezone or "Asia/Kolkata"

    from apps.billing.selectors import invoice_is_no_charge
    from apps.printjobs.services import bill_paper_mm

    db_lines = list(invoice.lines.all())
    lines = [
        {
            "name": ln.name_snapshot,
            "hsn_sac_code": ln.hsn_sac_code or "",
            "quantity": _qty(ln.quantity),
            "unit_price": _s(ln.unit_price),
            "amount": _s(ln.line_subtotal),
            "taxable_value": _s(ln.taxable_value),
            "tax_rate": None if no_tax else _rate(ln.tax_rate),
            "line_total": _s(ln.line_total),  # taxable + tax (print-agent legacy)
            # modifiers.md: already inside unit_price; printed as indented "+ Name" rows.
            "modifiers": modifier_display_rows(ln.modifiers),
            # line-discounts.md: money off this line (taxable_value is already net of it).
            "discount": _line_discount(ln),
            # packing-charge.md: parcel packing on this line (inside taxable_value).
            "packing_amount": _s(ln.packing_amount),
        }
        for ln in db_lines
    ]
    summary = [] if no_tax else [
        {
            "rate": _rate(row["rate"]),
            "taxable_value": _s(row["taxable_value"]),
            "cgst_rate": _rate(row["cgst_rate"]),
            "cgst_amount": _s(row["cgst_amount"]),
            "sgst_rate": _rate(row["sgst_rate"]),
            "sgst_amount": _s(row["sgst_amount"]),
            "igst_rate": _rate(row["igst_rate"]),
            "igst_amount": _s(row["igst_amount"]),
            "tax_amount": _s(row["tax_amount"]),
        }
        for row in rate_summary(db_lines)
        if row["tax_amount"] > 0 or row["taxable_value"] > 0
    ]
    payments = [
        {"method": p.method, "amount": _s(p.amount), "reference": p.reference or ""}
        for p in invoice.payments.all()
    ]

    disp = invoice_tax_display(tenant=tenant, invoice=invoice)
    paid = invoice_amount_paid(invoice)
    due = invoice_amount_due(invoice)
    pos_code = effective_place_of_supply(invoice, supplier) if gst_mode else ""
    supplier_state = supplier.get("state_code") or ""
    inter_state = bool(
        gst_mode and pos_code and supplier_state and pos_code != supplier_state
    )

    buyer = None
    if any(
        (invoice.buyer_name, invoice.buyer_gstin, invoice.buyer_address, invoice.buyer_phone)
    ):
        buyer = {
            "name": invoice.buyer_name,
            "gstin": invoice.buyer_gstin,
            "address": invoice.buyer_address,
            "phone": invoice.buyer_phone,
        }

    upi_qr = None
    vpa = tenant.upi_vpa
    if (
        invoice.status == Invoice.Status.OPEN
        and vpa
        and due > 0
        and currency.upper() == "INR"
    ):
        payee = tenant.upi_payee_name or supplier.get("trade_name") or tenant.name
        upi_qr = {
            "uri": upi_uri(vpa=vpa, payee=payee, amount=due, note=invoice.number),
            "vpa": vpa,
            "payee_name": payee,
            "amount": _s(due),
        }

    fssai = supplier.get("fssai_license") or ""
    issued_at = invoice.closed_at or invoice.created_at
    sc_applied = invoice.service_charge_type != Invoice.ChargeType.NONE and (
        invoice.service_charge_amount or 0
    ) > 0
    # No-GST bills (composition / unregistered) have nothing "inclusive" to say.
    inclusive = bool(invoice.prices_include_tax) and not no_tax
    # receipt.md § Compact bill: only the lines the law needs. The server blanks what an
    # older print app would still print (words, intra-state place of supply, the inclusive
    # legend, the default footer); the layout itself is the renderer's.
    compact = order is not None and order.is_quick_bill
    show_pos = bool(pos_code) and (not compact or inter_state or buyer is not None)
    legend = (
        gst.COMPOSITION_LEGEND
        if no_tax and regime == Tenant.TaxRegime.COMPOSITION
        else (INCLUSIVE_LEGEND if inclusive and gst_mode and not compact else "")
    )
    footer = supplier.get("bill_footer") or ("" if compact else DEFAULT_FOOTER)

    return {
        # --- identity / header ---
        "shop_name": supplier.get("trade_name") or tenant.name,
        "shop_code": tenant.slug,
        "currency_code": currency,
        "document_type": document_type,
        "layout": LAYOUT_COMPACT if compact else LAYOUT_FULL,
        # Open bills carry a provisional number (fiscal number is allocated at close),
        # so they print as a pre-bill, never as a tax invoice.
        "document_title": PRE_BILL_TITLE
        if invoice.status == Invoice.Status.OPEN
        else (
            UNREGISTERED_TITLE
            if unregistered
            else (DOCUMENT_TITLES.get(document_type, "TAX INVOICE") if gst_mode else "INVOICE")
        ),
        "is_provisional": invoice.status == Invoice.Status.OPEN,
        "invoice_number": invoice.number,
        "series": invoice.series,
        "financial_year": invoice.financial_year,
        "status": invoice.status,
        "is_duplicate": invoice.reprint_count > 0,
        "reprint_count": invoice.reprint_count,
        "closed_at": invoice.closed_at.isoformat() if invoice.closed_at else None,
        "issued_at": issued_at.isoformat() if issued_at else None,
        "issued_at_local": _local(issued_at, tz_name),
        "timezone": tz_name,
        # print-jobs.md § Paper width: browser printing uses the branch Bills printer's paper
        # (superadmin's choice, else what its app reports, else 80). Not frozen: it is today's
        # printer, not part of the bill.
        "paper_mm": bill_paper_mm(tenant, invoice=invoice),
        "table_label": order.table_label if order else "",
        "order_number": order.number if order else None,
        # takeaway-tokens.md: "TOKEN 23" under the header while the order is takeaway.
        "token_number": order.token_number if order is not None and order.shows_token else None,
        "token_label": order.token_label if order is not None else "",
        "supplier": {
            "legal_name": supplier.get("legal_name") or tenant.name,
            "trade_name": supplier.get("trade_name") or tenant.name,
            "branch_name": supplier.get("branch_name") or "",
            # A shop that is not GST registered prints no GSTIN (shop-profile.md § Regimes).
            "gstin": "" if unregistered else (supplier.get("gstin") or ""),
            "fssai_license": fssai,
            "address_lines": list(supplier.get("address_lines") or []),
            "state_code": supplier_state,
            "state_name": supplier.get("state_name") or gst.state_name(supplier_state),
            "phone": supplier.get("phone") or "",
            "tax_regime": regime,
        },
        "buyer": buyer,
        "place_of_supply": (
            {"state_code": pos_code, "state_name": gst.state_name(pos_code)}
            if show_pos
            else None
        ),
        "inter_state": inter_state,
        "reverse_charge": False,
        # --- lines + money ---
        "lines": lines,
        "subtotal": _s(invoice.subtotal),
        # tax-profile.md: prices already include GST; tax rows are "included", not added.
        "prices_include_tax": inclusive,
        # Item adjustments come off before the bill discount (line-discounts.md).
        "line_discount_amount": _s(invoice.line_discount_amount),
        "no_charge_amount": _s(invoice.no_charge_amount),
        "is_no_charge": invoice_is_no_charge(invoice),
        "discount_amount": _s(invoice.discount_amount),
        "discount_reason": invoice.discount_reason or "",
        "service_charge": {
            "applied": bool(sc_applied),
            "label": SERVICE_CHARGE_LABEL,
            "type": invoice.service_charge_type,
            "value": _s(invoice.service_charge_value),
            "amount": _s(invoice.service_charge_amount),
        },
        "service_charge_amount": _s(invoice.service_charge_amount),
        # packing-charge.md: "Packing charge" row after service charge (only when > 0).
        "packing_charge_amount": _s(invoice.packing_charge_amount),
        "taxable_value": _s(disp["taxable_value"]),
        "tax_summary": summary,
        "cgst_total": _s(disp["cgst_amount"] or 0),
        "sgst_total": _s(disp["sgst_amount"] or 0),
        "igst_total": _s(disp["igst_amount"] or 0),
        "tax_amount": _s(invoice.tax_amount),
        "round_off": _s(invoice.round_off),
        "total": _s(invoice.total),
        "grand_total": _s(invoice.total),
        "amount_in_words": rupees_in_words(invoice.total)
        if currency.upper() == "INR" and not compact
        else "",
        "amount_paid": _s(paid),
        "amount_due": _s(due),
        "payments": payments,
        # --- legacy summary keys (print agent / older clients) ---
        "gst_total": _s(disp["gst_total"]),
        "gst_rate_percent": _s(disp["gst_rate_percent"]),
        "tax_split_halves": bool(disp["tax_split_halves"]),
        "cgst_rate_percent": _s(disp["cgst_rate_percent"]),
        "sgst_rate_percent": _s(disp["sgst_rate_percent"]),
        "cgst_amount": _s(disp["cgst_amount"]),
        "sgst_amount": _s(disp["sgst_amount"]),
        # --- legal lines ---
        "fssai_line": f"FSSAI Lic. No. {fssai}" if fssai else "",
        "legend": legend,
        "footer": footer,
        "upi_qr": upi_qr,
    }
