"""Tax helpers for bill close and display."""

from dataclasses import dataclass


@dataclass(frozen=True)
class BillTaxResult:
    after_discount: int
    tax: int
    due: int
    cgst: int
    sgst: int
    taxable_value: int  # pre-tax base shown on invoice


def compute_bill_tax(
    subtotal: int,
    discount: int,
    tax_percent: float,
    tax_inclusive: bool,
    cgst_percent: float | None = None,
    sgst_percent: float | None = None,
) -> BillTaxResult:
    """
    EXCLUDE: tax added on top of (subtotal − discount).
    INCLUDE: menu prices already include tax; due stays after_discount.

    GST split: CGST + SGST amounts sum to tax (remainder on SGST).
    """
    after = max(0, int(subtotal) - max(0, int(discount)))
    cgst_r = float(cgst_percent) if cgst_percent is not None else float(tax_percent or 0) / 2
    sgst_r = float(sgst_percent) if sgst_percent is not None else float(tax_percent or 0) / 2
    rate = cgst_r + sgst_r
    if rate <= 0:
        rate = float(tax_percent or 0)
        cgst_r = rate / 2
        sgst_r = rate / 2

    if after <= 0 or rate <= 0:
        return BillTaxResult(after, 0, after, 0, 0, after)

    if tax_inclusive:
        taxable = round(after / (1 + rate / 100))
        tax = after - taxable
        due = after
    else:
        taxable = after
        tax = round(after * rate / 100)
        due = after + tax

    if tax <= 0 or rate <= 0:
        cgst_amt, sgst_amt = 0, 0
    else:
        cgst_amt = round(tax * cgst_r / rate)
        sgst_amt = tax - cgst_amt

    return BillTaxResult(after, tax, due, cgst_amt, sgst_amt, taxable)
