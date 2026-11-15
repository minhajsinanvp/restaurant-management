"""Receipt payload (Rule 46 CGST Rules) for browser print + ESC/POS print agent.

Contract: docs/v2/types/receipt.md. Closed bills render from ``supplier_snapshot`` —
never from live tenant data. All money values are strings (2 dp).
"""
from __future__ import annotations

from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.db.models import prefetch_related_objects

from apps.billing.legal import effective_place_of_supply, invoice_supplier, is_gst_currency
from apps.billing.models import Invoice
from apps.billing.tax_engine import rate_summary
from apps.catalog.modifier_services import modifier_display_rows
from apps.core import gst
from apps.core.models import Tenant, User
from apps.core.tax_services import invoice_tax_display
from apps.orders.contact import contact_payload
from apps.orders.models import Order

SERVICE_CHARGE_LABEL = "Service charge (voluntary)"
# receipt.md § Compact bill: every bill prints the short layout (quick bill, then table and
# ticket bills, 2026-10-24). Renderers keep "full" for payloads without the key.
LAYOUT_COMPACT = "compact"
# receipt.md § Bill looks (2026-10-29, user's choice): every bill, open or closed, tax invoice,
# bill of supply or unregistered, prints the heading BILL. ``document_type`` still says which
# document it is in law; open bills are told apart by ``is_provisional``, never by the heading.
BILL_TITLE = "BILL"
BRAND_LINE = "Billing software: MeelMate"
# receipt.md § Bill looks › Waiter on bills: "Waiter: " + 24 fits a 58 mm line (32 columns).
WAITER_NAME_MAX = 24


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


def bill_line_name(line) -> str:
    """The name a BILL prints for an invoice line (receipt.md § Bill looks › Size short names).

    A sized line frozen as "Chicken Biriyani (Half)" prints "Chicken Biriyani (H)": the size's
    ``short_name``, or, when that is blank, the first letter of the size name in capitals. Only
    when ``name_snapshot`` still ends with " (<size name>)"; a size renamed since the bill, or a
    size name that does not start with a letter ("250ml"), keeps the name as frozen. The line
    itself is never changed. Bills only: KOTs and credit notes print ``name_snapshot``.
    Reads ``line.variant``: load it with the lines (``build_receipt`` prefetches it)."""
    name = line.name_snapshot or ""
    if not line.variant_id:
        return name
    variant = line.variant
    size = variant.name or ""
    suffix = f" ({size})"
    if not size or not name.endswith(suffix):
        return name
    short = (variant.short_name or "").strip()
    if not short:
        if not size[0].isalpha():
            return name
        short = size[0].upper()
    return f"{name[: -len(suffix)]} ({short})"


def bill_waiter_name(tenant: Tenant, order) -> str:
    """``waiter_name`` (receipt.md § Bill looks › Waiter on bills): the login name of whoever
    took ``order`` (as the app shows staff, ``StaffRef.username``) with a capital first letter
    ("raju" → "Raju"), only when the superadmin switched ``Tenant.bill_waiter_name`` on and
    that person is a waiter; else ""."""
    if not tenant.bill_waiter_name or order is None or not order.taken_by_id:
        return ""
    user = order.taken_by
    if user.tenant_id != tenant.id or user.role != User.Role.WAITER:
        return ""
    name = (user.login_name or "")[:WAITER_NAME_MAX]
    return name[:1].upper() + name[1:]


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
    # bill_line_name reads each sized line's variant: one query for all of them, none when
    # no line has a size (or the caller already loaded them).
    prefetch_related_objects(db_lines, "variant")
    lines = [
        {
            # § Bill looks › Size short names: "Chicken Biriyani (H)" (KOTs keep the full name).
            "name": bill_line_name(ln),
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
        tenant.bill_upi_qr  # superadmin switch, off by default (receipt.md § Bill looks)
        and invoice.status == Invoice.Status.OPEN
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
    # legend, a default footer); the layout itself is the renderer's.
    show_pos = bool(pos_code) and (inter_state or buyer is not None)

    return {
        # --- identity / header ---
        "shop_name": supplier.get("trade_name") or tenant.name,
        "shop_code": tenant.slug,
        "currency_code": currency,
        "document_type": document_type,
        "layout": LAYOUT_COMPACT,
        "document_title": BILL_TITLE,
        # receipt.md § Bill looks: the superadmin's look for this shop (today's, not frozen).
        "bill_look": tenant.bill_look,
        "brand_line": BRAND_LINE if tenant.bill_brand_line else "",
        # § Bill looks › Waiter on bills: superadmin switch, waiters only (else "").
        "waiter_name": bill_waiter_name(tenant, order),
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
        # Compact bills print "Table: T4" only for an order at a table (receipt.md).
        "at_table": bool(order is not None and order.table_id),
        "order_number": order.number if order else None,
        # takeaway-tokens.md: "TOKEN 23" under the header while the order is takeaway.
        "token_number": order.token_number if order is not None and order.shows_token else None,
        "token_label": order.token_label if order is not None else "",
        # takeaway-tokens.md § Parcel contact: "Rahul · 98470 12345" under the token.
        **contact_payload(order),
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
        "amount_in_words": "",  # receipt.md § Compact bill: not printed (kept for older apps)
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
        # The composition legend is required; "Prices are inclusive of GST" is not printed.
        "legend": gst.COMPOSITION_LEGEND
        if no_tax and regime == Tenant.TaxRegime.COMPOSITION
        else "",
        "footer": supplier.get("bill_footer") or "",  # only the shop's own message
        "upi_qr": upi_qr,
    }
