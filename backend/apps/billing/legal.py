"""GST legal layer for invoices — tax recalculation, close snapshot, buyer details.

Contracts: docs/v2/types/billing.md (Tax maths, Buyer details) and receipt.md.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.billing.models import Invoice, InvoiceLine
from apps.billing.pricing import PricedBill, price_bill
from apps.billing.tax_engine import money
from apps.core import gst
from apps.core.models import Tenant
from apps.core.shop_profile import resolve_supplier

LINE_TAX_FIELDS = [
    "line_subtotal",
    "discount_amount",
    "line_tax",
    "line_total",
    "taxable_value",
    "cgst_rate",
    "sgst_rate",
    "igst_rate",
    "cgst_amount",
    "sgst_amount",
    "igst_amount",
    "packing_amount",
    "updated_at",
]


def is_frozen(invoice: Invoice) -> bool:
    """Closed/void invoices with a snapshot render from it, never from live tenant data."""
    return invoice.status != Invoice.Status.OPEN and bool(invoice.supplier_snapshot)


def invoice_supplier(invoice: Invoice) -> dict:
    if is_frozen(invoice):
        return dict(invoice.supplier_snapshot)
    return resolve_supplier(invoice.tenant, invoice.branch)


def is_gst_currency(currency_code: str | None) -> bool:
    return (currency_code or "INR").upper() == "INR"


def effective_place_of_supply(invoice: Invoice, supplier: dict | None = None) -> str:
    """Explicit override (service performed in another state) else the outlet's state.
    Never derived from the buyer's GSTIN — IGST Act §12(4)."""
    if invoice.place_of_supply_state:
        return invoice.place_of_supply_state
    supplier = supplier if supplier is not None else invoice_supplier(invoice)
    return supplier.get("state_code") or ""


TAX_MODULE = "settings.tax"


def tax_module_on(invoice: Invoice) -> bool:
    """The shop's Tax (GST) switch, read for open bills only: closed / void bills keep the
    document type they closed with."""
    if invoice.status != Invoice.Status.OPEN:
        return True
    return invoice.tenant.has_feature(TAX_MODULE)


def tax_context(invoice: Invoice) -> dict:
    supplier = invoice_supplier(invoice)
    regime = supplier.get("tax_regime") or Tenant.TaxRegime.REGULAR
    gst_mode = is_gst_currency(invoice.currency_code)
    supplier_state = supplier.get("state_code") or ""
    pos = effective_place_of_supply(invoice, supplier)
    inter_state = bool(gst_mode and supplier_state and pos and pos != supplier_state)
    composition = gst_mode and regime == Tenant.TaxRegime.COMPOSITION
    # shop-profile.md § Regimes: composition and unregistered shops collect no GST.
    # plan-modules.md: Tax (GST) switched off → the same Bill of supply path, for open
    # bills only (a closed bill never changes).
    no_tax = gst_mode and (
        regime in Tenant.NO_TAX_REGIMES or not tax_module_on(invoice)
    )
    return {
        "supplier": supplier,
        "regime": regime,
        "gst": gst_mode,
        "supplier_state": supplier_state,
        "place_of_supply": pos,
        "inter_state": inter_state,
        "composition": composition,
        "no_tax": no_tax,
        "document_type": (
            Invoice.DocumentType.BILL_OF_SUPPLY
            if no_tax
            else Invoice.DocumentType.TAX_INVOICE
        ),
    }


def price_invoice(invoice: Invoice, lines: list) -> PricedBill:
    """Price ``lines`` (bill order) as ``invoice`` — saved or not. No DB write, no lock; reads
    only the bill's tenant / branch (``tax_context``). The shared path of every real
    recalculation (``apply_tax``) and of the open-orders bill preview (quick-bill.md § Open
    orders screen), so a preview equals the bill it would make."""
    ctx = tax_context(invoice)
    priced = price_bill(
        lines=lines,
        discount_type=invoice.discount_type,
        discount_value=invoice.discount_value or Decimal("0"),
        service_charge_type=invoice.service_charge_type,
        service_charge_value=invoice.service_charge_value or Decimal("0"),
        packing_applied=invoice.packing_applied,
        prices_include_tax=invoice.prices_include_tax,
        inter_state=ctx["inter_state"],
        collect_tax=not ctx["no_tax"],
        gst=ctx["gst"],
    )
    priced.document_type = ctx["document_type"]
    return priced


def apply_tax(invoice: Invoice) -> Invoice:
    """Recompute the bill discount / service charge (sized on Σ line nets), every line's item
    adjustment, packing charge, taxable value + GST split and the invoice totals; save
    (``price_invoice``). Packing (packing-charge.md) only when the bill has
    ``packing_applied``; it is never part of the discount / service-charge bases."""
    lines = list(invoice.lines.all().order_by("created_at", "id"))
    priced = price_invoice(invoice, lines)
    bill = priced.bill
    for ln, pl in zip(lines, priced.lines):
        lt = pl.tax
        ln.line_subtotal = pl.line_subtotal
        ln.discount_amount = pl.discount_amount
        ln.packing_amount = pl.packing_amount
        ln.taxable_value = lt.taxable_value
        ln.cgst_rate = lt.cgst_rate
        ln.sgst_rate = lt.sgst_rate
        ln.igst_rate = lt.igst_rate
        ln.cgst_amount = lt.cgst_amount
        ln.sgst_amount = lt.sgst_amount
        ln.igst_amount = lt.igst_amount
        ln.line_tax = money(lt.tax)
        ln.line_total = money(lt.total)
    if lines:
        InvoiceLine.objects.bulk_update(lines, LINE_TAX_FIELDS)

    invoice.subtotal = bill.subtotal
    invoice.line_discount_amount = priced.line_discount_amount
    invoice.no_charge_amount = priced.no_charge_amount
    invoice.discount_amount = bill.discount_amount
    invoice.service_charge_amount = bill.service_charge_amount
    invoice.packing_charge_amount = bill.packing_charge_amount
    invoice.tax_amount = bill.tax_amount
    invoice.round_off = bill.round_off
    invoice.total = bill.total
    invoice.document_type = priced.document_type
    invoice.save(
        update_fields=[
            "subtotal",
            "line_discount_amount",
            "no_charge_amount",
            "discount_amount",
            "service_charge_amount",
            "packing_charge_amount",
            "tax_amount",
            "round_off",
            "total",
            "document_type",
            "updated_at",
        ]
    )
    # Callers re-read lines via invoice.lines; drop any prefetched cache.
    if hasattr(invoice, "_prefetched_objects_cache"):
        invoice._prefetched_objects_cache.pop("lines", None)
    return invoice


SNAPSHOT_KEYS = (
    "legal_name",
    "trade_name",
    "branch_name",
    "gstin",
    "fssai_license",
    "address_lines",
    "state_code",
    "state_name",
    "phone",
    "tax_regime",
    "bill_footer",
    "currency_code",
    "timezone",
)


def freeze_at_close(invoice: Invoice) -> Invoice:
    """Freeze supplier legal details, place of supply and line HSN/SAC. Call inside the
    close transaction, after the final recalculation and before status → closed."""
    supplier = resolve_supplier(invoice.tenant, invoice.branch)
    invoice.supplier_snapshot = {k: supplier.get(k) for k in SNAPSHOT_KEYS}
    if not invoice.place_of_supply_state:
        invoice.place_of_supply_state = supplier.get("state_code") or ""
    invoice.save(
        update_fields=["supplier_snapshot", "place_of_supply_state", "updated_at"]
    )
    blank = list(
        invoice.lines.filter(hsn_sac_code="").select_related("menu_item")
    )
    for ln in blank:
        ln.hsn_sac_code = (
            getattr(ln.menu_item, "hsn_sac_code", "") or gst.DEFAULT_SAC
        )
    if blank:
        InvoiceLine.objects.bulk_update(blank, ["hsn_sac_code", "updated_at"])
    return invoice


BUYER_FIELDS = ("buyer_name", "buyer_gstin", "buyer_address", "buyer_phone", "place_of_supply_state")


class BuyerValidationError(ValueError):
    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))


@transaction.atomic
def set_buyer_details(*, tenant: Tenant, invoice: Invoice, data: dict) -> Invoice:
    """Set B2B buyer details on an OPEN invoice and re-run tax.

    Blank buyer GSTIN = unregistered (B2C). The place of supply stays the outlet's
    state (IGST Act §12(4)) whatever the buyer's GSTIN; IGST applies only when an
    explicit ``place_of_supply_state`` override names another state (service
    performed there). Sending it blank clears the override.
    """
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, tenant=tenant)
    if invoice.status != Invoice.Status.OPEN:
        raise ValueError("Invoice is not open")

    errors: dict[str, str] = {}
    cleaned: dict[str, str] = {}
    limits = {
        "buyer_name": 255,
        "buyer_gstin": 15,
        "buyer_address": 512,
        "buyer_phone": 32,
        "place_of_supply_state": 2,
    }
    for key in BUYER_FIELDS:
        if key in data:
            raw = data.get(key)
            value = (raw or "").strip() if isinstance(raw, str) else ""
            if key != "buyer_gstin" and len(value) > limits[key]:
                errors[key] = f"Max {limits[key]} characters"
            cleaned[key] = value
    if "place_of_supply_state" in cleaned:
        try:
            cleaned["place_of_supply_state"] = gst.validate_state_code(
                cleaned["place_of_supply_state"]
            )
        except ValueError as exc:
            errors["place_of_supply_state"] = str(exc)
    if "buyer_gstin" in cleaned:
        try:
            cleaned["buyer_gstin"] = gst.validate_gstin(cleaned["buyer_gstin"])
        except ValueError as exc:
            errors["buyer_gstin"] = str(exc)
    if errors:
        raise BuyerValidationError(errors)

    # IGST Act §12(4): restaurant / catering services are supplied where they are
    # performed. The buyer's GSTIN state never changes the place of supply; only an
    # explicit ``place_of_supply_state`` (service performed in another state, e.g.
    # outdoor catering) does.

    for key, value in cleaned.items():
        setattr(invoice, key, value)
    if cleaned:
        invoice.save(update_fields=[*cleaned.keys(), "updated_at"])

    from apps.billing.services import invoice_amount_paid, recalculate_invoice

    invoice = recalculate_invoice(invoice)
    paid = invoice_amount_paid(invoice)
    if paid > invoice.total:
        raise ValueError(
            f"New total {invoice.total} is below amount paid {paid} — reduce payments first"
        )
    return invoice
