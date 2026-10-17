"""Parcel packing charge — pure helpers. Contract: docs/v2/types/packing-charge.md.

A bill with ``packing_applied`` charges each line ``qty × packing_unit_charge`` (the menu
item's per-unit charge, snapshotted when billed). Complimentary (nc) lines carry none. The
amount is added to the line's taxable value after the discounts and service charge
(``tax_engine.compute_bill``), so it is taxed at the line's own rate and SAC.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from apps.billing.line_discounts import LineDiscountType

ZERO = Decimal("0.00")
TWOPLACES = Decimal("0.01")


def line_packing_amount(*, applied: bool, discount_type: str, quantity, unit_charge) -> Decimal:
    """``qty × unit`` (2 dp, ROUND_HALF_UP) when the bill applies packing and the line is not
    complimentary; else 0. Negative inputs count as 0."""
    if not applied or discount_type == LineDiscountType.NC:
        return ZERO
    unit = Decimal(unit_charge or 0)
    qty = Decimal(quantity or 0)
    if unit <= 0 or qty <= 0:
        return ZERO
    return (qty * unit).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def packing_applies(*, is_parcel: bool, tenant) -> bool:
    """Whether a bill made (or re-flagged) now for an order charges packing."""
    return bool(is_parcel) and bool(getattr(tenant, "packing_charge_enabled", False))
