"""Bill pricing: bill lines + the bill's header → every amount a bill stores. Pure, no DB.

The one path from lines to totals. ``legal.apply_tax`` (every recalculation of a real bill)
and the open-orders bill preview (quick-bill.md § Open orders screen) both go through
``price_bill`` (via ``legal.price_invoice``), so a preview always equals the bill it would
make. Maths: billing.md § Tax maths (``tax_engine.compute_bill``), item adjustments
(line-discounts.md), parcel packing (packing-charge.md), bill discount / service charge.

``lines`` are bill lines, saved or not (``InvoiceLine`` or anything with ``quantity``,
``unit_price``, ``tax_rate``, ``discount_type``, ``discount_value``, ``packing_unit_charge``).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from apps.billing.line_discounts import LineDiscountType, line_discount_amount
from apps.billing.packing import line_packing_amount
from apps.billing.tax_engine import ZERO, BillTax, LineInput, LineTax, compute_bill, money

CHARGE_NONE = "none"
CHARGE_PERCENT = "percent"
CHARGE_FIXED = "fixed"


def charge_amount(
    *,
    charge_type: str,
    charge_value: Decimal,
    base: Decimal,
    cap_at_base: bool,
) -> Decimal:
    """Bill discount / service charge money: percent of ``base``, or fixed. Capped at
    ``base`` when discounting. ``ValueError`` on a percent above 100 or an unknown type."""
    value = charge_value if charge_value >= 0 else Decimal("0")
    if charge_type == CHARGE_NONE or value == 0:
        return Decimal("0.00")
    if charge_type == CHARGE_PERCENT:
        if value > Decimal("100"):
            raise ValueError("Percent must be between 0 and 100")
        amount = money(base * (value / Decimal("100")))
    elif charge_type == CHARGE_FIXED:
        amount = money(value)
    else:
        raise ValueError(f"Unknown charge type: {charge_type}")
    if cap_at_base and amount > base:
        amount = money(base)
    if amount < 0:
        amount = Decimal("0.00")
    return amount


@dataclass
class PricedLine:
    """What one bill line stores after pricing (``legal.LINE_TAX_FIELDS``)."""

    line_subtotal: Decimal  # qty × unit_price, gross
    discount_amount: Decimal  # item adjustment (line-discounts.md)
    packing_amount: Decimal  # parcel packing (packing-charge.md)
    tax: LineTax  # taxable value + GST split


@dataclass
class PricedBill:
    """What the bill stores after pricing. ``bill`` carries the header totals (subtotal,
    discount, service charge, packing, tax, round-off, total)."""

    lines: list[PricedLine]
    bill: BillTax
    line_discount_amount: Decimal  # Σ percent / fixed item adjustments
    no_charge_amount: Decimal  # Σ complimentary (nc) lines
    document_type: str = ""  # set by ``legal.price_invoice`` (tax invoice / bill of supply)


def price_bill(
    *,
    lines: list,
    discount_type: str,
    discount_value: Decimal,
    service_charge_type: str,
    service_charge_value: Decimal,
    packing_applied: bool,
    prices_include_tax: bool,
    inter_state: bool,
    collect_tax: bool,
    gst: bool,
) -> PricedBill:
    """Price ``lines`` (in bill order: ``created_at``, ``id``) as one bill.

    1. Each line: gross, item adjustment, packing (only when the bill applies it).
    2. Bill discount sized on Σ line nets (gross − item adjustment): a percent of the nets,
       or fixed capped at them; service charge on what is left after the discount.
    3. ``tax_engine.compute_bill``: shares, GST per line, totals, rupee round-off (GST only).
    """
    subtotals = [money(ln.quantity * ln.unit_price) for ln in lines]
    line_discounts = [
        line_discount_amount(ln.discount_type, ln.discount_value, sub)
        for ln, sub in zip(lines, subtotals)
    ]
    packings = [
        line_packing_amount(
            applied=packing_applied,
            discount_type=ln.discount_type,
            quantity=ln.quantity,
            unit_charge=ln.packing_unit_charge,
        )
        for ln in lines
    ]
    nets = money(sum((sub - ld for sub, ld in zip(subtotals, line_discounts)), Decimal("0")))
    discount_amount = charge_amount(
        charge_type=discount_type,
        charge_value=discount_value or Decimal("0"),
        base=nets,
        cap_at_base=True,
    )
    service_amount = charge_amount(
        charge_type=service_charge_type,
        charge_value=service_charge_value or Decimal("0"),
        base=money(nets - discount_amount),
        cap_at_base=False,
    )
    bill = compute_bill(
        lines=[
            LineInput(subtotal=sub, rate=ln.tax_rate, discount=ld, packing=pk)
            for ln, sub, ld, pk in zip(lines, subtotals, line_discounts, packings)
        ],
        discount_amount=discount_amount,
        service_charge_amount=service_amount,
        inter_state=inter_state,
        collect_tax=collect_tax,
        gst=gst,
        round_total=gst,
        prices_include_tax=prices_include_tax,
    )
    kinds = [ln.discount_type for ln in lines]
    return PricedBill(
        lines=[
            PricedLine(line_subtotal=sub, discount_amount=ld, packing_amount=pk, tax=lt)
            for sub, ld, pk, lt in zip(subtotals, line_discounts, packings, bill.lines)
        ],
        bill=bill,
        line_discount_amount=money(
            sum(
                (ld for ld, kind in zip(line_discounts, kinds)
                 if kind in (LineDiscountType.PERCENT, LineDiscountType.FIXED)),
                ZERO,
            )
        ),
        no_charge_amount=money(
            sum((ld for ld, kind in zip(line_discounts, kinds) if kind == LineDiscountType.NC), ZERO)
        ),
    )
