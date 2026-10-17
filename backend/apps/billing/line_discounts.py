"""Item adjustments — complimentary (NC) and item discounts. Pure helpers, no DB.

Contract: docs/v2/types/line-discounts.md. Shared by ``orders`` (the adjustment lives on the
order line) and ``billing`` (copied onto the invoice line, taxed by ``tax_engine``).

* ``percent``: 0 < value ≤ 100 → round(gross × value / 100)
* ``fixed``: value > 0 → min(value, gross) — money off the whole line
* ``nc``: complimentary = the whole gross (value is stored as 100)
* ``none``: nothing (value 0, reason blank)

All money is ``Decimal``, ``ROUND_HALF_UP``, 2 dp, and never exceeds the line's gross.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import models

ZERO = Decimal("0.00")
HUNDRED = Decimal("100")
TWOPLACES = Decimal("0.01")
REASON_MIN = 3
REASON_MAX = 255
MAX_VALUE = Decimal("9999999999.99")  # DecimalField(max_digits=12, decimal_places=2)


class LineDiscountType(models.TextChoices):
    NONE = "none", "None"
    PERCENT = "percent", "Percent"
    FIXED = "fixed", "Fixed"
    NC = "nc", "Complimentary"


class LineDiscountError(ValueError):
    """Invalid adjustment request → 400 ``validation_error`` (``field`` names the input)."""

    def __init__(self, message: str, field: str = "discount_type"):
        self.field = field
        super().__init__(message)


def money(value) -> Decimal:
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def line_gross(quantity, unit_price) -> Decimal:
    """``qty × unit_price`` (2 dp) — the same rounding as ``InvoiceLine.line_subtotal``."""
    return money(Decimal(quantity or 0) * Decimal(unit_price or 0))


def line_discount_amount(discount_type: str, discount_value, gross) -> Decimal:
    """Money off the line for this adjustment, capped at ``gross`` (never negative)."""
    gross = money(gross or 0)
    if gross <= 0 or not discount_type or discount_type == LineDiscountType.NONE:
        return ZERO
    value = Decimal(discount_value or 0)
    if discount_type == LineDiscountType.NC:
        amount = gross
    elif discount_type == LineDiscountType.PERCENT:
        amount = money(gross * min(max(value, Decimal("0")), HUNDRED) / HUNDRED)
    elif discount_type == LineDiscountType.FIXED:
        amount = money(max(value, Decimal("0")))
    else:
        return ZERO
    return min(amount, gross)


def clean_line_discount(discount_type, discount_value=None, reason=None) -> tuple[str, Decimal, str]:
    """Validate a request and return the normalised ``(type, value, reason)``.

    ``none`` → ``("none", 0, "")``; ``nc`` → value 100 (any sent value ignored). Percent must
    be 0 < v ≤ 100, fixed > 0 (it is capped at the line value later). A reason of ≥ 3
    characters is required unless ``none``. Raises ``LineDiscountError``.
    """
    kind = (discount_type or "").strip() if isinstance(discount_type, str) else ""
    if kind not in LineDiscountType.values:
        raise LineDiscountError("Pick none, percent, fixed or nc (complimentary).", "discount_type")
    if kind == LineDiscountType.NONE:
        return kind, ZERO, ""
    text = (reason or "").strip() if isinstance(reason, str) else ""
    if len(text) < REASON_MIN:
        raise LineDiscountError("Give a reason (at least 3 characters).", "reason")
    text = text[:REASON_MAX]
    if kind == LineDiscountType.NC:
        return kind, HUNDRED, text
    if discount_value is None or (isinstance(discount_value, str) and not discount_value.strip()):
        raise LineDiscountError("Enter the discount value.", "discount_value")
    try:
        value = Decimal(str(discount_value).strip())
    except (InvalidOperation, ValueError):
        raise LineDiscountError("The discount value must be a number.", "discount_value")
    if not value.is_finite():
        raise LineDiscountError("The discount value must be a number.", "discount_value")
    if value != value.quantize(TWOPLACES):
        raise LineDiscountError("Use at most 2 decimal places.", "discount_value")
    value = value.quantize(TWOPLACES)
    if kind == LineDiscountType.PERCENT:
        if value <= 0 or value > HUNDRED:
            raise LineDiscountError("A percent discount must be more than 0 and at most 100.", "discount_value")
    elif value <= 0 or value > MAX_VALUE:
        raise LineDiscountError("A fixed discount must be more than 0.", "discount_value")
    return kind, value, text


def approval_action(before_type: str, before_value, after_type: str, after_value) -> str | None:
    """Which manager approval this change needs, or ``None`` when it is free.

    Needs approval: turning an adjustment on or switching kind (``nc`` → ``no_charge``,
    ``percent`` / ``fixed`` → ``discount``), or raising the value within percent / fixed.
    Free: removing (``none``), lowering within the same kind, reason-only edits, nc → nc.
    """
    from apps.core.approvals import Approval

    after_type = after_type or LineDiscountType.NONE
    before_type = before_type or LineDiscountType.NONE
    if after_type == LineDiscountType.NONE:
        return None
    action = Approval.NO_CHARGE if after_type == LineDiscountType.NC else Approval.DISCOUNT
    if after_type != before_type:
        return action
    if after_type == LineDiscountType.NC:
        return None
    if Decimal(after_value or 0) > Decimal(before_value or 0):
        return action
    return None


def amount_unit(discount_type: str) -> str:
    """Approval ``amount_unit`` for a percent / fixed adjustment."""
    return "percent" if discount_type == LineDiscountType.PERCENT else "money"

