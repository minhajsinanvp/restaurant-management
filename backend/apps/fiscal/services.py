"""Credit notes (Section 34) and invoice reprints — docs/v2/types/credit-notes.md.

A credit note is a *reversal*: rates and taxable values are copied from the closed
invoice's lines (never re-computed by the tax engine) and scaled proportionally.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.billing.line_discounts import LineDiscountType
from apps.billing.locking import IdempotencyConflict, InvoiceNotClosed, lock_invoice
from apps.billing.models import Invoice, InvoiceLine
from apps.catalog.modifier_services import modifier_display_rows
from apps.core.models import Tenant, User
from apps.fiscal.models import CreditNote, CreditNoteLine, DocKind
from apps.fiscal.numbering import next_document_number

TWOPLACES = Decimal("0.01")
ZERO = Decimal("0.00")
_AMOUNT_FIELDS = ("taxable_value", "cgst_amount", "sgst_amount", "igst_amount", "line_total")


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


class CreditNoteError(ValueError):
    """Validation problem with a credit-note request → HTTP 400."""

    code = "credit_note_invalid"


@dataclass
class LineBasis:
    """What the invoice line contributed to the bill (tax-inclusive), for reversal."""

    taxable_value: Decimal
    cgst_rate: Decimal
    sgst_rate: Decimal
    igst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal

    @property
    def line_total(self) -> Decimal:
        return _money(self.taxable_value + self.cgst_amount + self.sgst_amount + self.igst_amount)

    def as_dict(self) -> dict[str, Decimal]:
        return {
            "taxable_value": self.taxable_value,
            "cgst_amount": self.cgst_amount,
            "sgst_amount": self.sgst_amount,
            "igst_amount": self.igst_amount,
            "line_total": self.line_total,
        }


def is_no_charge_line(line: InvoiceLine) -> bool:
    """Complimentary line (line-discounts.md): nothing was charged, nothing to refund."""
    return line.discount_type == LineDiscountType.NC


def line_basis(invoice: Invoice, line: InvoiceLine) -> LineBasis:
    """
    Per-line GST as frozen on the invoice. Older bills (before the per-line engine)
    have no ``taxable_value``/split amounts: derive them from the line net, the bill's
    discount/service-charge ratio and the stored ``tax_rate`` (CGST/SGST halves).

    A line with an item adjustment (line-discounts.md) was always taxed by the per-line
    engine, so its stored values are used even when they are all 0 (complimentary, or a
    fixed discount equal to the line value). The legacy fallback works on line nets too.
    """
    stored = (
        line.taxable_value
        or line.cgst_amount
        or line.sgst_amount
        or line.igst_amount
        or line.discount_amount
        or (line.discount_type or LineDiscountType.NONE) != LineDiscountType.NONE
    )
    if stored:
        return LineBasis(
            taxable_value=_money(line.taxable_value),
            cgst_rate=line.cgst_rate,
            sgst_rate=line.sgst_rate,
            igst_rate=line.igst_rate,
            cgst_amount=_money(line.cgst_amount),
            sgst_amount=_money(line.sgst_amount),
            igst_amount=_money(line.igst_amount),
        )
    # Legacy rows carry no item adjustments (nets == subtotal); kept net-based for safety.
    nets = (invoice.subtotal or ZERO) - (invoice.line_discount_amount or ZERO) - (
        invoice.no_charge_amount or ZERO
    )
    factor = Decimal("1")
    if nets > 0:
        factor = (nets - invoice.discount_amount + invoice.service_charge_amount) / nets
    taxable = _money((line.line_subtotal - (line.discount_amount or ZERO)) * factor)
    half = (line.tax_rate or ZERO) / 2
    half_amount = _money(taxable * half / Decimal("100"))
    return LineBasis(
        taxable_value=taxable,
        cgst_rate=half,
        sgst_rate=half,
        igst_rate=ZERO,
        cgst_amount=half_amount,
        sgst_amount=half_amount,
        igst_amount=ZERO,
    )


def credited_by_line(invoice: Invoice) -> dict:
    """{invoice_line_id: {quantity, taxable_value, ..., line_total}} already credited."""
    rows = (
        CreditNoteLine.objects.filter(credit_note__invoice=invoice)
        .values("invoice_line_id")
        .annotate(
            quantity=Coalesce(Sum("quantity"), Decimal("0")),
            **{f: Coalesce(Sum(f), Decimal("0")) for f in _AMOUNT_FIELDS},
        )
    )
    return {r["invoice_line_id"]: r for r in rows}


def credited_total(invoice: Invoice) -> Decimal:
    agg = CreditNote.objects.filter(invoice=invoice).aggregate(
        t=Coalesce(Sum("total"), Decimal("0"))
    )
    return _money(agg["t"])


def remaining_for_invoice(invoice: Invoice) -> dict:
    """What can still be credited — used by the refund UI and the validators."""
    lines = list(invoice.lines.all())
    done = credited_by_line(invoice)
    out = []
    for line in lines:
        basis = line_basis(invoice, line)
        prev = done.get(line.id, {})
        remaining_qty = line.quantity - prev.get("quantity", Decimal("0"))
        remaining_total = basis.line_total - prev.get("line_total", ZERO)
        if is_no_charge_line(line):  # complimentary: nothing to refund
            remaining_qty, remaining_total = Decimal("0"), ZERO
        out.append(
            {
                "invoice_line_id": str(line.id),
                "name": line.name_snapshot,
                "quantity": str(line.quantity),
                "unit_price": str(line.unit_price),
                "line_total": str(basis.line_total),
                "credited_quantity": str(prev.get("quantity", Decimal("0"))),
                "remaining_quantity": str(max(remaining_qty, Decimal("0"))),
                "remaining_total": str(max(_money(remaining_total), ZERO)),
                "modifiers": modifier_display_rows(line.modifiers),
                "discount_type": line.discount_type or LineDiscountType.NONE,
            }
        )
    total_left = max(_money(invoice.total - credited_total(invoice)), ZERO)
    return {"lines": out, "credited_total": str(credited_total(invoice)), "remaining_total": str(total_left)}


def _remaining_values(basis: LineBasis, prev: dict) -> dict[str, Decimal]:
    full = basis.as_dict()
    return {f: _money(full[f] - prev.get(f, ZERO)) for f in _AMOUNT_FIELDS}


def _scaled(values: dict[str, Decimal], fraction: Decimal, cap: dict[str, Decimal]) -> dict[str, Decimal]:
    out = {}
    for f in ("taxable_value", "cgst_amount", "sgst_amount", "igst_amount"):
        out[f] = min(_money(values[f] * fraction), cap[f])
    out["line_total"] = _money(
        out["taxable_value"] + out["cgst_amount"] + out["sgst_amount"] + out["igst_amount"]
    )
    return out


def _supplier_fallback(tenant: Tenant) -> dict:
    return {
        "legal_name": tenant.legal_name or tenant.name,
        "trade_name": tenant.name,
        "gstin": tenant.gstin,
        "fssai_license": tenant.fssai_license,
        "state_code": tenant.state_code,
        "address_line1": tenant.address_line1,
        "address_line2": tenant.address_line2,
        "city": tenant.city,
        "pincode": tenant.pincode,
        "phone": tenant.phone,
    }


@transaction.atomic
def create_credit_note(
    *,
    tenant: Tenant,
    invoice: Invoice,
    mode: str,
    reason_code: str,
    refund_method: str,
    reason_note: str = "",
    lines: list[dict] | None = None,
    amount: Decimal | None = None,
    restock: bool = False,
    created_by: User | None = None,
    approved_by: User | None = None,
    idempotency_key: str = "",
    request_id: str = "",
) -> CreditNote:
    """
    Issue a credit note against a CLOSED invoice. The invoice row is locked so two
    refunds at once cannot exceed what remains. Returns the note; ``note.replayed`` is
    True when ``idempotency_key`` matched an existing note for this invoice.
    """
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    key = (idempotency_key or "").strip()[:64]
    invoice = lock_invoice(tenant, invoice.pk)
    if key:
        existing = CreditNote.objects.for_tenant(tenant).filter(idempotency_key=key).first()
        if existing is not None:
            if existing.invoice_id != invoice.id:
                raise IdempotencyConflict("This refund key was already used for another bill.")
            existing.replayed = True
            return existing
    if invoice.status != Invoice.Status.CLOSED:
        raise InvoiceNotClosed("Credit notes can only be issued against a closed bill.")
    if mode not in CreditNote.Mode.values:
        raise CreditNoteError("mode must be full, lines or amount")
    if reason_code not in CreditNote.Reason.values:
        raise CreditNoteError("Unknown reason_code")
    reason_note = (reason_note or "").strip()[:255]
    if reason_code == CreditNote.Reason.OTHER and len(reason_note) < 3:
        raise CreditNoteError("Describe the reason (min 3 characters) when reason is 'other'")
    if refund_method not in CreditNote.RefundMethod.values:
        raise CreditNoteError("Unknown refund_method")
    if restock and mode == CreditNote.Mode.AMOUNT:
        raise CreditNoteError("Restock needs item quantities — use full or lines mode")

    inv_lines = {ln.id: ln for ln in invoice.lines.select_related("menu_item", "variant")}
    done = credited_by_line(invoice)
    already = credited_total(invoice)
    left_total = _money(invoice.total - already)
    if inv_lines and all(is_no_charge_line(ln) for ln in inv_lines.values()):
        raise CreditNoteError("This bill was complimentary (no charge) — there is nothing to refund.")
    if left_total <= 0:
        raise CreditNoteError("This bill has already been fully credited")

    planned: list[tuple[InvoiceLine, Decimal, dict[str, Decimal]]] = []
    if mode == CreditNote.Mode.FULL:
        for line in inv_lines.values():
            if is_no_charge_line(line):
                continue  # complimentary: nothing to refund (and nothing to restock)
            prev = done.get(line.id, {})
            values = _remaining_values(line_basis(invoice, line), prev)
            qty = line.quantity - prev.get("quantity", Decimal("0"))
            if values["line_total"] > 0 or qty > 0:
                planned.append((line, max(qty, Decimal("0")), values))
    elif mode == CreditNote.Mode.LINES:
        if not lines:
            raise CreditNoteError("Select at least one line")
        seen = set()
        for item in lines:
            line = inv_lines.get(item["invoice_line_id"])
            if line is None:
                raise CreditNoteError("Line does not belong to this bill")
            if line.id in seen:
                raise CreditNoteError("Each line can appear once")
            seen.add(line.id)
            if is_no_charge_line(line):
                raise CreditNoteError(
                    f"{line.name_snapshot} was complimentary (no charge) — there is nothing to refund."
                )
            qty = Decimal(item["quantity"])
            prev = done.get(line.id, {})
            remaining_qty = line.quantity - prev.get("quantity", Decimal("0"))
            if qty <= 0:
                raise CreditNoteError("Quantity must be positive")
            if qty > remaining_qty:
                raise CreditNoteError(
                    f"{line.name_snapshot}: only {remaining_qty.normalize()} left to credit"
                )
            basis = line_basis(invoice, line)
            remaining = _remaining_values(basis, prev)
            if qty == remaining_qty:
                values = remaining  # last slice takes the exact remainder (no paise drift)
            else:
                values = _scaled(basis.as_dict(), qty / line.quantity, remaining)
            planned.append((line, qty, values))
    else:  # AMOUNT: value-only reversal spread over the bill's remaining lines
        if amount is None or amount <= 0:
            raise CreditNoteError("amount must be positive")
        amount = _money(amount)
        if amount > left_total:
            raise CreditNoteError(f"amount exceeds what is left to credit ({left_total})")
        remaining_by_line = [
            (line, _remaining_values(line_basis(invoice, line), done.get(line.id, {})))
            for line in inv_lines.values()
        ]
        base = sum((v["line_total"] for _, v in remaining_by_line), ZERO)
        if base <= 0:
            raise CreditNoteError("Nothing left to credit on the bill's lines")
        fraction = min(amount / base, Decimal("1"))
        for line, remaining in remaining_by_line:
            if remaining["line_total"] <= 0:
                continue
            planned.append((line, Decimal("0"), _scaled(remaining, fraction, remaining)))

    if not planned:
        raise CreditNoteError("Nothing left to credit on this bill")

    lines_total = sum((v["line_total"] for _, _, v in planned), ZERO)
    closes_bill = False
    if mode == CreditNote.Mode.LINES:
        # Does this note credit every remaining quantity and value on the bill? Then it
        # also carries the bill's round-off (like FULL), else that residue is stranded.
        taken = {line.id: (qty, values) for line, qty, values in planned}
        closes_bill = True
        for line in inv_lines.values():
            if is_no_charge_line(line):
                continue  # nothing left on a complimentary line
            prev = done.get(line.id, {})
            left_qty = line.quantity - prev.get("quantity", Decimal("0"))
            left_val = _remaining_values(line_basis(invoice, line), prev)["line_total"]
            qty, values = taken.get(line.id, (Decimal("0"), {"line_total": ZERO}))
            if left_qty - qty > 0 or left_val - values["line_total"] > 0:
                closes_bill = False
                break
    if mode == CreditNote.Mode.FULL or closes_bill:
        total = left_total  # includes the bill's round-off so the full refund = amount paid
    elif mode == CreditNote.Mode.AMOUNT:
        total = amount
    else:
        total = lines_total
    total = _money(total)
    if total > left_total:
        raise CreditNoteError(f"Credit exceeds what is left on the bill ({left_total})")

    doc = next_document_number(tenant=tenant, doc_kind=DocKind.CREDIT_NOTE, branch=invoice.branch)
    sums = {
        f: sum((v[f] for _, _, v in planned), ZERO)
        for f in ("taxable_value", "cgst_amount", "sgst_amount", "igst_amount")
    }
    tax_total = _money(sums["cgst_amount"] + sums["sgst_amount"] + sums["igst_amount"])
    try:
        with transaction.atomic():
            note = CreditNote.objects.create(
                tenant=tenant,
                invoice=invoice,
                branch=invoice.branch,
                number=doc.number,
                series=doc.series,
                financial_year=doc.financial_year,
                mode=mode,
                reason_code=reason_code,
                reason_note=reason_note,
                refund_method=refund_method,
                restock=bool(restock),
                currency_code=invoice.currency_code,
                taxable_total=_money(sums["taxable_value"]),
                cgst_total=_money(sums["cgst_amount"]),
                sgst_total=_money(sums["sgst_amount"]),
                igst_total=_money(sums["igst_amount"]),
                tax_total=tax_total,
                round_off=_money(total - lines_total),
                total=total,
                original_invoice_number=invoice.number,
                original_invoice_date=invoice.closed_at,
                supplier_snapshot=invoice.supplier_snapshot or _supplier_fallback(tenant),
                buyer_snapshot={
                    "name": invoice.buyer_name,
                    "gstin": invoice.buyer_gstin,
                    "address": invoice.buyer_address,
                    "phone": invoice.buyer_phone,
                    "place_of_supply_state": invoice.place_of_supply_state,
                },
                created_by=created_by,
                approved_by=approved_by,
                idempotency_key=key,
                issued_at=timezone.now(),
            )
    except IntegrityError:
        if not key:
            raise
        raise IdempotencyConflict("This refund key is already being used; refresh and retry.")

    for line, qty, values in planned:
        basis = line_basis(invoice, line)
        CreditNoteLine.objects.create(
            tenant=tenant,
            credit_note=note,
            invoice_line=line,
            name_snapshot=line.name_snapshot,
            hsn_sac_code=line.hsn_sac_code,
            quantity=qty,
            unit_price=line.unit_price,
            taxable_value=values["taxable_value"],
            cgst_rate=basis.cgst_rate,
            sgst_rate=basis.sgst_rate,
            igst_rate=basis.igst_rate,
            cgst_amount=values["cgst_amount"],
            sgst_amount=values["sgst_amount"],
            igst_amount=values["igst_amount"],
            line_total=values["line_total"],
            modifiers=list(line.modifiers or []),  # display only (modifiers.md)
        )
        if restock and qty > 0:
            from apps.inventory.services import restock_for_menu_return

            restock_for_menu_return(
                tenant=tenant,
                menu_item=line.menu_item,
                variant=line.variant,  # same size share as the sale deduction
                quantity=qty,
                reason=f"return:{note.number}:{line.menu_item.slug}×{qty.normalize()}",
                request_id=request_id,
            )
    note.replayed = False
    return note


@transaction.atomic
def mark_invoice_reprinted(*, tenant: Tenant, invoice: Invoice) -> Invoice:
    """Bump ``reprint_count`` (receipt shows DUPLICATE). Only closed bills reprint."""
    invoice = lock_invoice(tenant, invoice.pk)
    if invoice.status != Invoice.Status.CLOSED:
        raise InvoiceNotClosed("Only a closed bill can be reprinted.")
    Invoice.objects.filter(pk=invoice.pk).update(reprint_count=F("reprint_count") + 1)
    invoice.refresh_from_db()
    return invoice


@transaction.atomic
def mark_credit_note_reprinted(*, tenant: Tenant, note: CreditNote) -> CreditNote:
    CreditNote.objects.filter(pk=note.pk, tenant=tenant).update(
        reprint_count=F("reprint_count") + 1
    )
    note.refresh_from_db()
    return note
